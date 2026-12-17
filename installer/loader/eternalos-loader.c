// ds-os installer loader: runs from RAM on the device, exposes one vendor USB interface (FunctionFS over configfs,
// WinUSB-compatible), receives the chunk protocol (installer/PROTOCOL.md) and writes the target.
//
//   eternalos-loader --target /dev/mmcblk1 [--files-root DIR | --mount DEV:FSTYPE[:MOUNTPOINT]] [--udc NAME]
//               [--vid 1209 --pid 0001] [--no-gadget FILE_EP_DIR] [--max-chunk BYTES]
//
// As PID 1 (the initramfs init) it also mounts proc/sys/dev/configfs first. Static, no libc beyond glibc/musl.
#define _GNU_SOURCE
#include <dirent.h>
#include <endian.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/usb/functionfs.h>
#include <linux/fs.h>
#include <linux/usb/ch9.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#define MAGIC 0x31495344u
#define HDR 16
#define PROTO_VERSION 2  // v2 adds the file service (running OS only) and mode/caps in HELLO; see installer/PROTOCOL.md
#define ALIGN 512
enum { C_HELLO = 1, C_BEGIN, C_CHUNK, C_END_ENTRY, C_DONE, C_ABORT };
enum { E_MAGIC = 1, E_CRC, E_STATE, E_TOO_BIG, E_IO, E_PATH, E_GAP, E_VERIFY, E_UNSUPPORTED };
enum { K_RAW = 1, K_FILE = 2 };
#define MAX_ENTRIES 4096
#define FILE_TMP_PREFIX ".eternalos-install-"

static void logf_(const char *fmt, ...) {
  va_list ap; va_start(ap, fmt); fputs("eternalos-loader: ", stdout); vprintf(fmt, ap); fputc('\n', stdout); fflush(stdout); va_end(ap);
}

// ---------- crc32 ----------
static uint32_t crc_tab[256];
static void crc_init(void) {
  for (uint32_t n = 0; n < 256; n++) { uint32_t c = n; for (int k = 0; k < 8; k++) c = c & 1 ? 0xedb88320u ^ (c >> 1) : c >> 1; crc_tab[n] = c; }
}
static uint32_t crc32_up(uint32_t crc, const uint8_t *p, size_t n) {
  uint32_t c = ~crc; while (n--) c = crc_tab[(c ^ *p++) & 0xff] ^ (c >> 8); return ~c;
}

// ---------- config ----------
static const char *target_path = NULL, *files_root = NULL, *mount_dev = NULL, *mount_fs = "ext4", *mount_point = "/mnt/data";
static const char *udc_name = NULL, *ffs_dir = "/dev/ffs";
static int can_reboot = 0;
static uint16_t vid = 0x1209, pid = 0x0001;
static uint32_t max_chunk = 256 * 1024;
static uint64_t target_bytes = 0;
static int target_fd = -1, target_is_blk = 0;

// ---------- session state ----------
struct entry {
  uint8_t kind;
  char *path, *tmp;
  uint64_t size, offset, committed;
  uint32_t crc;
  int complete, fd;
};
static struct entry *ents = NULL; static uint32_t nents = 0;
static uint32_t plan_crc = 0; static int have_plan = 0, files_ready = 0, finished = 0;

static void close_entry(struct entry *e) {
  if (e->fd >= 0) { close(e->fd); e->fd = -1; }
  if (e->tmp) {
    unlink(e->tmp);
    free(e->tmp);
    e->tmp = NULL;
  }
}

static void free_plan(void) {
  for (uint32_t i = 0; i < nents; i++) {
    close_entry(&ents[i]);
    free(ents[i].path);
  }
  free(ents); ents = NULL; nents = 0; have_plan = 0;
}

// ---------- reply helpers ----------
static uint8_t *obuf; static size_t obuf_cap;
static int ep_in = -1, ep_out = -1;
static int send_msg(uint8_t cmd, uint16_t seq, const void *payload, uint32_t len) {
  size_t total = HDR + len; size_t pad = (total % ALIGN == 0) ? 1 : 0;
  if (total + pad > obuf_cap) return -1;
  memset(obuf, 0, total + pad);
  uint32_t m = htole32(MAGIC), l = htole32(len), c = htole32(len ? crc32_up(0, payload, len) : 0); uint16_t s = htole16(seq);
  memcpy(obuf, &m, 4); obuf[4] = cmd; memcpy(obuf + 6, &s, 2); memcpy(obuf + 8, &l, 4); memcpy(obuf + 12, &c, 4);
  if (len) memcpy(obuf + HDR, payload, len);
  ssize_t w = write(ep_in, obuf, total + pad);
  return w == (ssize_t)(total + pad) ? 0 : -1;
}
static int send_ok(uint8_t cmd, uint16_t seq, const void *p, uint32_t n) { return send_msg(cmd | 0x80, seq, p, n); }
static int send_err(uint16_t seq, uint32_t code, uint32_t aux, const char *fmt, ...) {
  uint8_t b[8 + 160]; va_list ap; va_start(ap, fmt); int n = vsnprintf((char *)b + 8, 160, fmt, ap); va_end(ap);
  if (n < 0) n = 0;
  if (n > 159) n = 159;
  uint32_t c = htole32(code), a = htole32(aux); memcpy(b, &c, 4); memcpy(b + 4, &a, 4);
  logf_("error %u: %.*s", code, n, b + 8);
  return send_msg(0xff, seq, b, 8 + n);
}
static void put64(uint8_t *p, uint64_t v) { v = htole64(v); memcpy(p, &v, 8); }
static void put32(uint8_t *p, uint32_t v) { v = htole32(v); memcpy(p, &v, 4); }
static uint64_t get64(const uint8_t *p) { uint64_t v; memcpy(&v, p, 8); return le64toh(v); }
static uint32_t get32(const uint8_t *p) { uint32_t v; memcpy(&v, p, 4); return le32toh(v); }
static uint16_t get16(const uint8_t *p) { uint16_t v; memcpy(&v, p, 2); return le16toh(v); }

// ---------- target + files ----------
static uint64_t fd_size(int fd) {
  struct stat st; if (fstat(fd, &st) < 0) return 0;
  if (S_ISBLK(st.st_mode)) { uint64_t sz = 0; if (ioctl(fd, BLKGETSIZE64, &sz) == 0) return sz; return 0; }
  return (uint64_t)st.st_size;
}
static int open_target(void) {
  target_fd = open(target_path, O_RDWR | O_CLOEXEC);
  if (target_fd < 0) { logf_("open target %s: %s", target_path, strerror(errno)); return -1; }
  struct stat st; fstat(target_fd, &st); target_is_blk = S_ISBLK(st.st_mode);
  target_bytes = fd_size(target_fd);
  logf_("target %s, %llu bytes%s", target_path, (unsigned long long)target_bytes, target_is_blk ? " (block device)" : " (file)");
  return 0;
}
static uint64_t files_free(void) {
  if (!files_root && !mount_dev) return UINT64_MAX;
  if (!files_ready) return UINT64_MAX; // not mounted yet, checked when the first file starts
  struct statvfs sv; if (statvfs(files_root, &sv) < 0) return 0;
  return (uint64_t)sv.f_bavail * sv.f_frsize;
}
static int mkdirs(const char *root, const char *rel) {
  char buf[4096]; snprintf(buf, sizeof buf, "%s/%s", root, rel);
  for (char *p = buf + strlen(root) + 1; *p; p++) if (*p == '/') { *p = 0; if (mkdir(buf, 0755) < 0 && errno != EEXIST) return -1; *p = '/'; }
  return 0;
}
// Relative, no "..", no empty or "." components, no NUL, bounded.
static int path_ok(const char *p) {
  size_t n = strlen(p); if (n == 0 || n > 1024 || p[0] == '/') return 0;
  const char *s = p;
  while (*s) {
    const char *e = strchr(s, '/'); size_t l = e ? (size_t)(e - s) : strlen(s);
    if (l == 0 || !strncasecmp(s, FILE_TMP_PREFIX, sizeof FILE_TMP_PREFIX - 1)) return 0;
    if ((l == 1 && s[0] == '.') || (l == 2 && s[0] == '.' && s[1] == '.')) return 0;
    if (!e) break;
    s = e + 1;
  }
  return 1;
}
static int ensure_files_root(uint16_t seq, uint64_t need) {
  if (files_ready) return 0;
  if (mount_dev) {
    // The image is written; make the kernel re-read its partition table, then mount the data partition.
    if (target_is_blk) { fsync(target_fd); if (ioctl(target_fd, BLKRRPART, 0) < 0) logf_("BLKRRPART: %s", strerror(errno)); usleep(300000); }
    mkdir(mount_point, 0755);
    if (mount(mount_dev, mount_point, mount_fs, 0, NULL) < 0) { send_err(seq, E_IO, 0, "mount %s: %s", mount_dev, strerror(errno)); return -1; }
    files_root = mount_point;
  }
  if (!files_root) { send_err(seq, E_UNSUPPORTED, 0, "no files root configured"); return -1; }
  files_ready = 1;
  uint64_t fr = files_free();
  if (fr != UINT64_MAX && need > fr) { send_err(seq, E_TOO_BIG, 0, "files need %llu bytes, %llu free", (unsigned long long)need, (unsigned long long)fr); return -1; }
  return 0;
}
static int entry_fd(struct entry *e, uint16_t seq) {
  if (e->kind == K_RAW) return target_fd;
  if (e->fd >= 0) return e->fd;
  uint64_t need = 0; for (uint32_t i = 0; i < nents; i++) if (ents[i].kind == K_FILE) need += ents[i].size;
  if (ensure_files_root(seq, need) < 0) return -1;
  if (mkdirs(files_root, e->path) < 0) { send_err(seq, E_IO, 0, "mkdir for %s: %s", e->path, strerror(errno)); return -1; }
  const char *slash = strrchr(e->path, '/');
  int dirlen = slash ? (int)(slash - e->path + 1) : 0;
  char *tmp;
  if (asprintf(&tmp, "%s/%.*s" FILE_TMP_PREFIX "XXXXXX", files_root, dirlen, e->path) < 0) {
    send_err(seq, E_IO, 0, "allocate temporary path"); return -1;
  }
  int fd = mkostemp(tmp, O_CLOEXEC);
  if (fd < 0) {
    send_err(seq, E_IO, 0, "open temporary file for %s: %s", e->path, strerror(errno));
    free(tmp);
    return -1;
  }
  // The loader's ext4 volume supports Unix modes. Other volumes can supply their own permissions.
  fchmod(fd, 0644);
  e->tmp = tmp;
  return e->fd = fd;
}

static int publish_file(struct entry *e) {
  char full[4200];
  int len = snprintf(full, sizeof full, "%s/%s", files_root, e->path);
  if (len < 0 || (size_t)len >= sizeof full) { errno = ENAMETOOLONG; return -1; }
  char *slash = strrchr(full, '/');
  *slash = 0;
  int dirfd = open(full, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
  *slash = '/';
  if (dirfd < 0) return -1;
  int result = 0;
  if (e->tmp) {
    result = rename(e->tmp, full);
    if (result == 0) { free(e->tmp); e->tmp = NULL; }
  }
  if (result == 0) result = fsync(dirfd);
  int saved = errno;
  close(dirfd);
  errno = saved;
  return result;
}
static int pwrite_all(int fd, const uint8_t *p, size_t n, uint64_t off) {
  while (n) { ssize_t w = pwrite(fd, p, n, (off_t)off); if (w < 0) { if (errno == EINTR) continue; return -1; } if (w == 0) { errno = EIO; return -1; } p += w; n -= (size_t)w; off += (uint64_t)w; }
  return 0;
}
// CRC of [off, off+len) of fd, read back from the medium (drops the page cache first so it is the card, not RAM).
static int crc_range(int fd, uint64_t off, uint64_t len, uint32_t *out) {
  static uint8_t *rb = NULL; const size_t RB = 1 << 20; if (len && !rb && !(rb = malloc(RB))) return -1;
  if (fdatasync(fd) < 0) return -1;
  posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED);
  if (target_is_blk && fd == target_fd) ioctl(fd, BLKFLSBUF, 0);
  uint32_t c = 0;
  while (len) {
    size_t n = len < RB ? (size_t)len : RB; ssize_t r = pread(fd, rb, n, (off_t)off);
    if (r <= 0) return -1;
    c = crc32_up(c, rb, (size_t)r); off += (uint64_t)r; len -= (uint64_t)r;
  }
  *out = c; return 0;
}

// ---------- command handlers ----------
static void do_hello(uint16_t seq) {
  uint8_t p[32]; put32(p, PROTO_VERSION); put32(p + 4, max_chunk); put64(p + 8, target_bytes); put64(p + 16, files_free());
  put32(p + 24, 1 /* mode: installer loader */); put32(p + 28, 1 /* caps: install commands */);
  send_ok(C_HELLO, seq, p, sizeof p);
}
static void do_begin(uint16_t seq, const uint8_t *p, uint32_t len) {
  if (finished) { send_err(seq, E_STATE, 0, "already finished"); return; }
  uint32_t sid = crc32_up(0, p, len);
  if (have_plan && sid == plan_crc) goto reply; // same plan again: this is a resume, keep the committed counts
  if (len < 4) { send_err(seq, E_STATE, 0, "short plan"); return; }
  uint32_t n = get32(p);
  if (n == 0 || n > MAX_ENTRIES) { send_err(seq, E_STATE, 0, "bad entry count"); return; }
  struct entry *ne = calloc(n, sizeof *ne); uint32_t off = 4; uint64_t file_total = 0;
  for (uint32_t i = 0; i < n; i++) {
    if (off + 24 > len) { send_err(seq, E_STATE, 0, "truncated plan"); free(ne); return; }
    ne[i].kind = p[off]; uint16_t pl = get16(p + off + 2); ne[i].size = get64(p + off + 4); ne[i].offset = get64(p + off + 12); ne[i].crc = get32(p + off + 20); ne[i].fd = -1;
    if (off + 24 + pl > len) { send_err(seq, E_STATE, 0, "truncated plan"); goto bad; }
    ne[i].path = strndup((const char *)p + off + 24, pl); off += 24u + pl;
    if (ne[i].kind == K_RAW) {
      if (ne[i].offset > target_bytes || ne[i].size > target_bytes - ne[i].offset) {
        send_err(seq, E_TOO_BIG, i, "entry %u needs bytes %llu..%llu, target holds %llu", i, (unsigned long long)ne[i].offset, (unsigned long long)(ne[i].offset + ne[i].size), (unsigned long long)target_bytes); goto bad; }
    } else if (ne[i].kind == K_FILE) {
      if (!path_ok(ne[i].path)) { send_err(seq, E_PATH, i, "entry %u: bad path", i); goto bad; }
      file_total += ne[i].size;
    } else { send_err(seq, E_STATE, i, "entry %u: unknown kind", i); goto bad; }
  }
  { uint64_t fr = files_free(); if (fr != UINT64_MAX && file_total > fr) { send_err(seq, E_TOO_BIG, 0, "files need %llu bytes, %llu free", (unsigned long long)file_total, (unsigned long long)fr); goto bad; } }
  free_plan(); ents = ne; nents = n; plan_crc = sid; have_plan = 1;
  logf_("plan: %u entries", n);
reply: {
    uint8_t *r = malloc(4 + 16 * (size_t)nents); put32(r, nents);
    for (uint32_t i = 0; i < nents; i++) { put64(r + 4 + 16 * i, ents[i].committed); memset(r + 12 + 16 * i, 0, 8); r[12 + 16 * i] = (uint8_t)ents[i].complete; }
    send_ok(C_BEGIN, seq, r, 4 + 16 * nents); free(r); return;
  }
bad:
  for (uint32_t i = 0; i < n; i++) free(ne[i].path);
  free(ne);
}
static void do_chunk(uint16_t seq, const uint8_t *p, uint32_t len) {
  if (!have_plan || finished) { send_err(seq, E_STATE, 0, "no plan"); return; }
  if (len < 12) { send_err(seq, E_STATE, 0, "short chunk"); return; }
  uint32_t idx = get32(p); uint64_t off = get64(p + 4); const uint8_t *d = p + 12; uint64_t dl = len - 12;
  if (idx >= nents) { send_err(seq, E_STATE, 0, "bad entry %u", idx); return; }
  struct entry *e = &ents[idx];
  if (e->complete) { uint8_t r[8]; put64(r, e->committed); send_ok(C_CHUNK, seq, r, 8); return; }
  if (dl > max_chunk || off > e->size || dl > e->size - off) { send_err(seq, E_TOO_BIG, 0, "chunk outside entry"); return; }
  if (off > e->committed) { send_err(seq, E_GAP, (uint32_t)e->committed, "gap: have %llu, got offset %llu", (unsigned long long)e->committed, (unsigned long long)off); return; }
  if (off + dl > e->committed) { // new data (or the new tail of a retransmit)
    int fd = entry_fd(e, seq); if (fd < 0) return;
    uint64_t base = e->kind == K_RAW ? e->offset : 0;
    if (pwrite_all(fd, d, dl, base + off) < 0) { send_err(seq, E_IO, 0, "write: %s", strerror(errno)); return; }
    e->committed = off + dl;
  }
  uint8_t r[8]; put64(r, e->committed); send_ok(C_CHUNK, seq, r, 8);
}
static void do_end_entry(uint16_t seq, const uint8_t *p, uint32_t len) {
  if (!have_plan || len < 4) { send_err(seq, E_STATE, 0, "no plan"); return; }
  uint32_t idx = get32(p); if (idx >= nents) { send_err(seq, E_STATE, 0, "bad entry"); return; }
  struct entry *e = &ents[idx];
  if (e->committed != e->size) { send_err(seq, E_STATE, (uint32_t)e->committed, "entry %u incomplete: %llu of %llu", idx, (unsigned long long)e->committed, (unsigned long long)e->size); return; }
  if (!e->complete) {
    int fd = (e->size || e->kind == K_FILE) ? entry_fd(e, seq) : -1; // empty files are still created
    if (fd < 0 && (e->size || e->kind == K_FILE)) return;
    uint32_t c = 0;
    if (e->kind == K_FILE) {
      struct stat st;
      if (fstat(fd, &st) < 0) { send_err(seq, E_IO, 0, "stat: %s", strerror(errno)); return; }
      if ((uint64_t)st.st_size != e->size) {
        close_entry(e);
        e->committed = 0;
        send_err(seq, E_VERIFY, 0, "entry %u size differs from plan", idx); return;
      }
    }
    if (fd >= 0 && crc_range(fd, e->kind == K_RAW ? e->offset : 0, e->size, &c) < 0) { send_err(seq, E_IO, 0, "readback: %s", strerror(errno)); return; }
    if (c != e->crc) {
      close_entry(e);
      e->committed = 0; // the host must send it all again
      send_err(seq, E_VERIFY, 0, "entry %u readback crc %08x, expected %08x", idx, c, e->crc); return;
    }
    if (e->kind == K_FILE && publish_file(e) < 0) { send_err(seq, E_IO, 0, "publish %s: %s", e->path, strerror(errno)); return; }
    e->complete = 1;
    close_entry(e);
    logf_("entry %u done (%s)", idx, e->path);
  }
  send_ok(C_END_ENTRY, seq, NULL, 0);
}
static void do_done(uint16_t seq, const uint8_t *p, uint32_t len) {
  if (!have_plan) { send_err(seq, E_STATE, 0, "no plan"); return; }
  for (uint32_t i = 0; i < nents; i++) if (!ents[i].complete) { send_err(seq, E_STATE, i, "entry %u not complete", i); return; }
  uint32_t flags = len >= 4 ? get32(p) : 0;
  sync(); if (target_fd >= 0) fsync(target_fd);
  if (files_ready && mount_dev) umount(mount_point);
  finished = 1; logf_("all done");
  send_ok(C_DONE, seq, NULL, 0);
  if ((flags & 1) && can_reboot) { sync(); reboot(RB_AUTOBOOT); }
}

// ---------- gadget ----------
static int wfile(const char *path, const char *val) {
  int fd = open(path, O_WRONLY | O_CLOEXEC); if (fd < 0) return -1;
  ssize_t w = write(fd, val, strlen(val)); close(fd); return w < 0 ? -1 : 0;
}
static int wf(const char *dir, const char *name, const char *val) {
  char p[512]; snprintf(p, sizeof p, "%s/%s", dir, name);
  if (wfile(p, val) < 0) { logf_("write %s: %s", p, strerror(errno)); return -1; }
  return 0;
}
static int mk(const char *path) { if (mkdir(path, 0755) < 0 && errno != EEXIST) { logf_("mkdir %s: %s", path, strerror(errno)); return -1; } return 0; }

#define G "/sys/kernel/config/usb_gadget/eternalos"
static int setup_configfs(void) {
  char b[256], v[64];
  mk("/sys/kernel/config/usb_gadget"); if (mk(G) < 0) return -1;
  snprintf(v, sizeof v, "0x%04x", vid); wf(G, "idVendor", v); snprintf(v, sizeof v, "0x%04x", pid); wf(G, "idProduct", v);
  wf(G, "bcdUSB", "0x0210"); wf(G, "bcdDevice", "0x0100");
  mk(G "/strings"); mk(G "/strings/0x409");
  wf(G "/strings/0x409", "manufacturer", "EternalOS"); wf(G "/strings/0x409", "product", "EternalOS installer"); wf(G "/strings/0x409", "serialnumber", "eternalos-loader-1");
  mk(G "/configs"); mk(G "/configs/c.1"); mk(G "/configs/c.1/strings"); mk(G "/configs/c.1/strings/0x409");
  wf(G "/configs/c.1/strings/0x409", "configuration", "installer"); wf(G "/configs/c.1", "MaxPower", "250");
  if (mk(G "/functions") < 0 || mk(G "/functions/ffs.eternalos") < 0) return -1;
  // Microsoft OS descriptors: Windows asks string 0xEE, gets "MSFT100" + this vendor code, then reads the compat ID
  // (WINUSB) that FunctionFS supplies for the interface, and binds the inbox WinUSB driver by itself.
  mk(G "/os_desc"); wf(G "/os_desc", "b_vendor_code", "0xcd"); wf(G "/os_desc", "qw_sign", "MSFT100"); wf(G "/os_desc", "use", "1");
  snprintf(b, sizeof b, "%s/os_desc/c.1", G); if (symlink(G "/configs/c.1", b) < 0 && errno != EEXIST) logf_("os_desc link: %s", strerror(errno));
  if (symlink(G "/functions/ffs.eternalos", G "/configs/c.1/ffs.eternalos") < 0 && errno != EEXIST) { logf_("function link: %s", strerror(errno)); return -1; }
  return 0;
}

struct __attribute__((packed)) desc_v2 {
  struct usb_functionfs_descs_head_v2 head; __le32 fs_count, hs_count, os_count;
  struct __attribute__((packed)) {
    struct usb_interface_descriptor intf; struct usb_endpoint_descriptor_no_audio out, in;
  } fs, hs;
  struct __attribute__((packed)) {
    struct usb_os_desc_header hdr; struct usb_ext_compat_desc c;
  } os;
};
static int write_descriptors(int ep0) {
  struct desc_v2 d; memset(&d, 0, sizeof d);
  d.head.magic = htole32(FUNCTIONFS_DESCRIPTORS_MAGIC_V2);
  d.head.length = htole32(sizeof d);
  d.head.flags = htole32(FUNCTIONFS_HAS_FS_DESC | FUNCTIONFS_HAS_HS_DESC | FUNCTIONFS_HAS_MS_OS_DESC);
  d.fs_count = htole32(3); d.hs_count = htole32(3); d.os_count = htole32(1);
  for (int hs = 0; hs < 2; hs++) {
    __typeof__(d.fs) *s = hs ? &d.hs : &d.fs;
    s->intf.bLength = sizeof s->intf; s->intf.bDescriptorType = USB_DT_INTERFACE; s->intf.bNumEndpoints = 2;
    s->intf.bInterfaceClass = 0xff; s->intf.bInterfaceSubClass = 0x44; s->intf.bInterfaceProtocol = 0x53; s->intf.iInterface = 1;
    s->out.bLength = sizeof s->out; s->out.bDescriptorType = USB_DT_ENDPOINT; s->out.bEndpointAddress = 1 | USB_DIR_OUT; s->out.bmAttributes = USB_ENDPOINT_XFER_BULK;
    s->in.bLength = sizeof s->in; s->in.bDescriptorType = USB_DT_ENDPOINT; s->in.bEndpointAddress = 2 | USB_DIR_IN; s->in.bmAttributes = USB_ENDPOINT_XFER_BULK;
    s->out.wMaxPacketSize = s->in.wMaxPacketSize = htole16(hs ? 512 : 64);
  }
  d.os.hdr.interface = 0; d.os.hdr.dwLength = htole32(sizeof d.os); d.os.hdr.bcdVersion = htole16(1); d.os.hdr.wIndex = htole16(4); d.os.hdr.bCount = 1; // extended compat ID
  d.os.c.bFirstInterfaceNumber = 0; d.os.c.Reserved1 = 1; memcpy(d.os.c.CompatibleID, "WINUSB\0\0", 8);
  if (write(ep0, &d, sizeof d) != (ssize_t)sizeof d) { logf_("write descriptors: %s", strerror(errno)); return -1; }
  struct __attribute__((packed)) { struct usb_functionfs_strings_head head; __le16 lang; char s[16]; } st;
  memset(&st, 0, sizeof st); st.head.magic = htole32(FUNCTIONFS_STRINGS_MAGIC); st.head.length = htole32(sizeof st); st.head.str_count = htole32(1); st.head.lang_count = htole32(1);
  st.lang = htole16(0x409); memcpy(st.s, "EternalOS loader", 13);
  size_t slen = sizeof st.head + 2 + 13;
  st.head.length = htole32((uint32_t)slen);
  if (write(ep0, &st, slen) != (ssize_t)slen) { logf_("write strings: %s", strerror(errno)); return -1; }
  return 0;
}
static void *ep0_thread(void *arg) {
  int ep0 = (int)(intptr_t)arg; struct usb_functionfs_event ev;
  for (;;) {
    ssize_t r = read(ep0, &ev, sizeof ev); if (r < (ssize_t)sizeof ev) { if (r < 0 && (errno == EINTR || errno == EAGAIN)) continue; logf_("ep0 closed"); return NULL; }
    switch (ev.type) {
    case FUNCTIONFS_SETUP: // nothing vendor-specific is served on ep0: stall by doing I/O in the wrong direction
      if (ev.u.setup.bRequestType & USB_DIR_IN) { if (write(ep0, NULL, 0) < 0) {} } else { if (read(ep0, NULL, 0) < 0) {} }
      break;
    case FUNCTIONFS_ENABLE: logf_("host configured the interface"); break;
    case FUNCTIONFS_DISABLE: logf_("host left the interface"); break;
    default: break;
    }
  }
}
static int find_udc(char *out, size_t n) {
  DIR *d = opendir("/sys/class/udc"); if (!d) return -1; struct dirent *e;
  while ((e = readdir(d))) if (e->d_name[0] != '.') { snprintf(out, n, "%s", e->d_name); closedir(d); return 0; }
  closedir(d); return -1;
}
static int bring_up_gadget(void) {
  if (setup_configfs() < 0) return -1;
  mk(ffs_dir);
  if (mount("eternalos", ffs_dir, "functionfs", 0, NULL) < 0 && errno != EBUSY) { logf_("mount functionfs: %s", strerror(errno)); return -1; }
  char p[256]; snprintf(p, sizeof p, "%s/ep0", ffs_dir);
  int ep0 = open(p, O_RDWR | O_CLOEXEC); if (ep0 < 0) { logf_("open ep0: %s", strerror(errno)); return -1; }
  if (write_descriptors(ep0) < 0) return -1;
  pthread_t th; pthread_create(&th, NULL, ep0_thread, (void *)(intptr_t)ep0); pthread_detach(th);
  snprintf(p, sizeof p, "%s/ep1", ffs_dir); ep_out = open(p, O_RDONLY | O_CLOEXEC);
  snprintf(p, sizeof p, "%s/ep2", ffs_dir); ep_in = open(p, O_WRONLY | O_CLOEXEC);
  if (ep_out < 0 || ep_in < 0) { logf_("open endpoints: %s", strerror(errno)); return -1; }
  char udc[256]; if (udc_name) snprintf(udc, sizeof udc, "%s", udc_name); else if (find_udc(udc, sizeof udc) < 0) { logf_("no UDC in /sys/class/udc"); return -1; }
  if (wf(G, "UDC", udc) < 0) return -1;
  logf_("gadget up on %s (%04x:%04x)", udc, vid, pid);
  return 0;
}

static volatile sig_atomic_t stop_flag = 0;
static void on_term(int sig) { (void)sig; stop_flag = 1; }
// Unbind and remove the gadget so a second run (tests, or a restarted loader) starts clean.
static void teardown_gadget(void) {
  wf(G, "UDC", "\n");
  unlink(G "/os_desc/c.1"); unlink(G "/configs/c.1/ffs.eternalos");
  rmdir(G "/configs/c.1/strings/0x409"); rmdir(G "/configs/c.1"); rmdir(G "/functions/ffs.eternalos");
  rmdir(G "/strings/0x409"); rmdir(G);
  if (ep_out >= 0) close(ep_out);
  if (ep_in >= 0) close(ep_in);
  umount(ffs_dir);
}

// ---------- main ----------
static void serve(void) {
  size_t ibuf_cap = (size_t)max_chunk + 4096; uint8_t *ibuf = malloc(ibuf_cap);
  obuf_cap = 4096 + 16 * (size_t)MAX_ENTRIES + 64; obuf = malloc(obuf_cap);
  logf_("ready");
  while (!stop_flag) {
    ssize_t n = read(ep_out, ibuf, ibuf_cap);
    if (n < 0) { if (errno == EINTR) continue; if (errno == ESHUTDOWN || errno == ECONNRESET || errno == EAGAIN) { usleep(100000); continue; } logf_("read: %s", strerror(errno)); usleep(200000); continue; }
    if (n < HDR || get32(ibuf) != MAGIC) { send_err(0, E_MAGIC, 0, "bad header"); continue; }
    uint8_t cmd = ibuf[4]; uint16_t seq = get16(ibuf + 6); uint32_t len = get32(ibuf + 8), want = get32(ibuf + 12);
    if ((size_t)n < HDR + (size_t)len) { send_err(seq, E_MAGIC, 0, "truncated message (%zd of %u)", n, HDR + len); continue; }
    const uint8_t *p = ibuf + HDR;
    if ((len ? crc32_up(0, p, len) : 0) != want) { send_err(seq, E_CRC, 0, "payload crc mismatch"); continue; }
    switch (cmd) {
    case C_HELLO: do_hello(seq); break;
    case C_BEGIN: do_begin(seq, p, len); break;
    case C_CHUNK: do_chunk(seq, p, len); break;
    case C_END_ENTRY: do_end_entry(seq, p, len); break;
    case C_DONE: do_done(seq, p, len); break;
    case C_ABORT: free_plan(); finished = 0; send_ok(C_ABORT, seq, NULL, 0); logf_("aborted"); break;
    default: send_err(seq, E_UNSUPPORTED, cmd, "unknown command %u", cmd);
    }
  }
}

int main(int argc, char **argv) {
  crc_init(); setvbuf(stdout, NULL, _IOLBF, 0);
  if (getpid() == 1) {
    mount("proc", "/proc", "proc", 0, NULL); mount("sysfs", "/sys", "sysfs", 0, NULL); mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
    mount("configfs", "/sys/kernel/config", "configfs", 0, NULL); can_reboot = 1;
  }
  for (int i = 1; i < argc; i++) {
    const char *a = argv[i]; const char *v = i + 1 < argc ? argv[i + 1] : NULL;
    if (!strcmp(a, "--target") && v) target_path = argv[++i];
    else if (!strcmp(a, "--files-root") && v) files_root = argv[++i];
    else if (!strcmp(a, "--mount") && v) { // DEV:FSTYPE[:MOUNTPOINT]
      char *s = strdup(argv[++i]); mount_dev = s; char *c = strchr(s, ':');
      if (c) { *c++ = 0; mount_fs = c; char *c2 = strchr(c, ':'); if (c2) { *c2++ = 0; mount_point = c2; } }
    }
    else if (!strcmp(a, "--udc") && v) udc_name = argv[++i];
    else if (!strcmp(a, "--vid") && v) vid = (uint16_t)strtoul(argv[++i], NULL, 16);
    else if (!strcmp(a, "--pid") && v) pid = (uint16_t)strtoul(argv[++i], NULL, 16);
    else if (!strcmp(a, "--max-chunk") && v) max_chunk = (uint32_t)strtoul(argv[++i], NULL, 0);
    else if (!strcmp(a, "--ffs-dir") && v) ffs_dir = argv[++i];
    else if (!strcmp(a, "--allow-reboot")) can_reboot = 1;
    else if (!strcmp(a, "--no-reboot")) can_reboot = 0;
    else { fprintf(stderr, "usage: %s --target PATH (--files-root DIR | --mount DEV:FS[:MNT]) [--udc N] [--vid H --pid H] [--max-chunk N] [--ffs-dir D]\n", argv[0]); return 2; }
  }
  if (!target_path) { fprintf(stderr, "eternalos-loader: --target is required\n"); return 2; }
  signal(SIGPIPE, SIG_IGN);
  struct sigaction sa; memset(&sa, 0, sizeof sa); sa.sa_handler = on_term; sigaction(SIGTERM, &sa, NULL); sigaction(SIGINT, &sa, NULL); // no SA_RESTART: read() must return
  if (open_target() < 0) return 1;
  if (bring_up_gadget() < 0) { teardown_gadget(); return 1; }
  serve();
  free_plan();
  teardown_gadget();
  logf_("stopped");
  return 0;
}
