/* Exercise the real loader handlers against ordinary files, without a USB gadget. */
#define main loader_main
#include "../loader/eternalos-loader.c"
#undef main
#include <assert.h>

int main(int argc, char **argv) {
  assert(argc == 3);
  files_root = argv[1];
  ep_in = open("/dev/null", O_WRONLY);
  uint8_t replies[512];
  obuf = replies;
  obuf_cap = sizeof replies;
  crc_init();

  assert(chdir(files_root) == 0);
  int original = open("keep.bin", O_CREAT | O_WRONLY | O_EXCL, 0644);
  assert(original >= 0 && write(original, "old", 3) == 3 && close(original) == 0);
  const char *path = !strcmp(argv[2], "partial") ? "keep.bin" : "new.bin";
  uint8_t plan[4 + 24 + 8] = {0};
  put32(plan, 1);
  plan[4] = K_FILE;
  plan[6] = (uint8_t)strlen(path);
  put64(plan + 8, 4);
  put32(plan + 24, crc32_up(0, (const uint8_t *)"data", 4));
  memcpy(plan + 28, path, strlen(path));
  do_begin(1, plan, 28 + strlen(path));
  assert(replies[4] == (C_BEGIN | 0x80));

  uint8_t chunk[12 + 4] = {0};
  memcpy(chunk + 12, !strcmp(argv[2], "crc") ? "bad!" : "data", 4);
  do_chunk(2, chunk, !strcmp(argv[2], "partial") ? 14 : sizeof chunk);
  assert(replies[4] == (C_CHUNK | 0x80));

  if (!strcmp(argv[2], "partial")) {
    original = open(path, O_RDONLY);
    char data[4] = {0};
    assert(original >= 0 && read(original, data, sizeof data) == 3 && !memcmp(data, "old", 3));
    close(original);
    do_begin(3, plan, 28 + strlen(path));
    assert(get64(replies + HDR + 4) == 2);
    do_chunk(4, chunk, sizeof chunk);
  } else if (!strcmp(argv[2], "size")) {
    assert(ftruncate(ents[0].fd, 5) == 0);
  }

  do_end_entry(5, chunk, 4);
  if (strcmp(argv[2], "partial")) {
    assert(replies[4] == 0xff && get32(replies + HDR) == E_VERIFY);
    assert(access(path, F_OK) == -1 && errno == ENOENT);
    do_begin(6, plan, 28 + strlen(path));
    assert(get64(replies + HDR + 4) == 0);
    memcpy(chunk + 12, "data", 4);
    do_chunk(7, chunk, sizeof chunk);
    do_end_entry(8, chunk, 4);
  }
  assert(replies[4] == (C_END_ENTRY | 0x80));
  original = open(path, O_RDONLY);
  char data[5] = {0};
  assert(original >= 0 && read(original, data, sizeof data) == 4 && !memcmp(data, "data", 4));
  close(original);
  free_plan();
  return 0;
}
