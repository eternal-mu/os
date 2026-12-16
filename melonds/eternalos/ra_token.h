// ds-os RetroAchievements: the one thing kept between sessions is the user name and the token RA handed back (never the password).
// A tiny JSON file, mode 0600, written through a temp file and renamed so a crash never leaves half a token. Signing out deletes it.
#pragma once
#include <cerrno>
#include <cstdio>
#include <fcntl.h>
#include <string>
#include <sys/stat.h>
#include <unistd.h>

namespace EternalOS::Ra {

struct Login {
    std::string user, token;
    bool ok() const { return !user.empty() && !token.empty(); }
};

class TokenStore {
public:
    explicit TokenStore(std::string path) : path_(std::move(path)) {}

    bool Save(const Login& l) const {
        if (path_.empty() || !l.ok() || Bad(l.user) || Bad(l.token)) return false;
        const std::string tmp = path_ + ".tmp";
        ::unlink(tmp.c_str());
        const int fd = ::open(tmp.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0600); // 0600 from the first byte
        if (fd < 0) return false;
        const std::string body = "{\"user\":\"" + l.user + "\",\"token\":\"" + l.token + "\"}\n";
        const bool ok = ::write(fd, body.data(), body.size()) == static_cast<ssize_t>(body.size());
        ::close(fd);
        if (!ok || ::rename(tmp.c_str(), path_.c_str()) != 0) return ::unlink(tmp.c_str()), false;
        return true;
    }
    Login Load() const {
        Login l;
        if (path_.empty()) return l;
        FILE* f = std::fopen(path_.c_str(), "r");
        if (!f) return l;
        char buf[1024];
        const size_t n = std::fread(buf, 1, sizeof buf - 1, f);
        std::fclose(f);
        buf[n] = 0;
        const std::string s(buf);
        l.user = Field(s, "user"), l.token = Field(s, "token");
        return l.ok() ? l : Login{};
    }
    /// Deletes the file. True when no token file remains.
    bool Clear() const {
        if (path_.empty()) return true;
        ::unlink((path_ + ".tmp").c_str());
        return ::unlink(path_.c_str()) == 0 || errno == ENOENT;
    }
    const std::string& Path() const { return path_; }

private:
    // RA user names and tokens are [A-Za-z0-9_-]; anything else is not ours to write into JSON
    static bool Bad(const std::string& s) {
        for (unsigned char c : s)
            if (c < 0x20 || c == '"' || c == '\\' || c >= 0x7F) return true;
        return false;
    }
    static std::string Field(const std::string& s, const char* key) {
        const std::string k = std::string("\"") + key + "\":\"";
        const size_t a = s.find(k);
        if (a == std::string::npos) return {};
        const size_t b = s.find('"', a + k.size());
        return b == std::string::npos ? std::string() : s.substr(a + k.size(), b - a - k.size());
    }
    std::string path_;
};

} // namespace EternalOS::Ra
