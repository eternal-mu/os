#include <cstdio>
#include <cstdarg>
#include <string>
#include "Platform.h"
namespace melonDS::Platform {
struct FileHandle { FILE* f; };
FileHandle* OpenFile(const std::string& p, FileMode m) {
  const char* md = (m & FileMode::Write) ? ((m & FileMode::Read) ? ((m & FileMode::NoCreate) ? "rb+" : "wb+") : "wb") : "rb";
  if ((m & FileMode::ReadWrite) == FileMode::ReadWrite && (m & FileMode::NoCreate)) md = "rb+";
  FILE* f = fopen(p.c_str(), md); return f ? new FileHandle{f} : nullptr; }
FileHandle* OpenLocalFile(const std::string& p, FileMode m) { return OpenFile(p, m); }
bool CloseFile(FileHandle* h) { fclose(h->f); delete h; return true; }
bool FileSeek(FileHandle* h, s64 o, FileSeekOrigin w) { return fseek(h->f, o, w==FileSeekOrigin::Start?SEEK_SET:w==FileSeekOrigin::Current?SEEK_CUR:SEEK_END)==0; }
u64 FileRead(void* d, u64 s, u64 c, FileHandle* h) { return fread(d, s, c, h->f); }
u64 FileWrite(const void* d, u64 s, u64 c, FileHandle* h) { return fwrite(d, s, c, h->f); }
bool FileFlush(FileHandle* h) { return fflush(h->f)==0; }
u64 FileLength(FileHandle* h) { long p=ftell(h->f); fseek(h->f,0,SEEK_END); long l=ftell(h->f); fseek(h->f,p,SEEK_SET); return l; }
void Log(LogLevel, const char* fmt, ...) { va_list a; va_start(a,fmt); vfprintf(stderr,fmt,a); va_end(a); }
}
