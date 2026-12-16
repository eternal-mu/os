/* Host-built unit tests for the request/reply codec.  tests/settings-app/run.sh */
#include <stdio.h>
#include <string.h>
#include "sbproto.h"

static int fails, runs;
#define CHECK(c) do { runs++; if (!(c)) { fails++; printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

int main(void)
{
    char b[256], v[64], pool[128];
    const char *ptrs[8];
    sb_req r;
    int n;

    sb_req_begin(&r, b, sizeof b, 7, "settings.set");
    sb_req_str(&r, "key", "screen.top.mode"); sb_req_str(&r, "value", "fill");
    CHECK(sb_req_end(&r) > 0);
    CHECK(strcmp(b, "{\"id\":7,\"cmd\":\"settings.set\",\"key\":\"screen.top.mode\",\"value\":\"fill\"}") == 0);

    sb_req_begin(&r, b, sizeof b, 1, "ota.auto"); sb_req_bool(&r, "enabled", 1); sb_req_end(&r);
    CHECK(strcmp(b, "{\"id\":1,\"cmd\":\"ota.auto\",\"enabled\":true}") == 0);
    sb_req_begin(&r, b, sizeof b, 2, "settings.set"); sb_req_str(&r, "key", "display.brightness"); sb_req_int(&r, "value", -5); sb_req_end(&r);
    CHECK(strstr(b, "\"value\":-5}") != NULL);

    /* escaping: quote, backslash, control char; a password with those must survive */
    sb_req_begin(&r, b, sizeof b, 3, "test.escape"); sb_req_str(&r, "password", "a\"b\\c\n"); n = sb_req_end(&r);
    CHECK(n > 0 && strstr(b, "\"password\":\"a\\\"b\\\\c\\u000a\"}") != NULL);

    /* too small: reports failure, never writes past the buffer */
    { char small[24]; sb_req_begin(&r, small, sizeof small, 1, "settings.schema"); sb_req_str(&r, "key", "x"); CHECK(sb_req_end(&r) == -1); CHECK(strlen(small) < sizeof small); }

    {
        const char *ok = "{\"v\": 1, \"id\": 7, \"ok\": true, \"result\": {\"value\": \"fill\", \"n\": 42, \"flag\": false, \"x\": null, \"s\": \"a\\\"b\"}}";
        const char *bad = "{\"v\": 1, \"id\": 7, \"ok\": false, \"error\": \"bad_value\"}";
        CHECK(sb_reply_ok(ok) && !sb_reply_ok(bad));
        CHECK(sb_field(ok, "value", v, sizeof v) && strcmp(v, "fill") == 0);
        CHECK(sb_field(ok, "n", v, sizeof v) && strcmp(v, "42") == 0);
        CHECK(sb_field(ok, "flag", v, sizeof v) && strcmp(v, "false") == 0);
        CHECK(sb_field(ok, "x", v, sizeof v) && v[0] == 0);
        CHECK(sb_field(ok, "s", v, sizeof v) && strcmp(v, "a\"b") == 0);
        CHECK(!sb_field(ok, "missing", v, sizeof v) && v[0] == 0);
        sb_reply_error(bad, v, sizeof v); CHECK(strcmp(v, "bad_value") == 0);
        sb_reply_error(ok, v, sizeof v); CHECK(v[0] == 0);
        { const char *m = "{\"v\": 1, \"ok\": false, \"error\": \"bad_credentials\", \"message\": \"Wrong user name or password.\"}";
          sb_reply_message(m, v, sizeof v); CHECK(strcmp(v, "Wrong user name or password.") == 0);
          sb_reply_message(bad, v, sizeof v); CHECK(v[0] == 0); }
        CHECK(sb_field(ok, "value", v, 3) && strcmp(v, "fi") == 0); /* truncates, stays terminated */
    }
    {   /* a value equal to a key name is not a key */
        const char *t = "{\"ok\": true, \"result\": {\"state\": \"channel\", \"channel\": \"beta\"}}";
        CHECK(sb_field(t, "channel", v, sizeof v) && strcmp(v, "beta") == 0);
    }
    {
        const char *t = "{\"ok\": true, \"result\": {\"keys\": [\"default\", \"f12\", \"gu\\\"ide\"]}}";
        n = sb_str_array(t, "keys", pool, sizeof pool, ptrs, 8);
        CHECK(n == 3 && strcmp(ptrs[0], "default") == 0 && strcmp(ptrs[1], "f12") == 0 && strcmp(ptrs[2], "gu\"ide") == 0);
        CHECK(sb_str_array(t, "nope", pool, sizeof pool, ptrs, 8) == 0);
        CHECK(sb_str_array(t, "keys", pool, sizeof pool, ptrs, 2) == 2);
    }
    {   /* an array of objects (games.list): nested braces and braces inside strings do not end an object */
        const char *t = "{\"ok\": true, \"result\": {\"total\": 2, \"games\": [{\"id\": \"a1\", \"title\": \"x}\\\" {y\", \"homebrew\": true}, {\"id\": \"b2\", \"o\": {\"k\": 1}, \"title\": \"t2\"}]}}";
        char obj[200];
        const char *cur = sb_obj_array(t, "games");
        CHECK(cur != NULL && sb_obj_array(t, "nope") == NULL);
        cur = sb_obj_next(cur, obj, sizeof obj);
        CHECK(cur && sb_field(obj, "id", v, sizeof v) && strcmp(v, "a1") == 0 && sb_field(obj, "title", v, sizeof v) && strcmp(v, "x}\" {y") == 0);
        CHECK(sb_field(obj, "homebrew", v, sizeof v) && strcmp(v, "true") == 0);
        cur = sb_obj_next(cur, obj, sizeof obj);
        CHECK(cur && sb_field(obj, "id", v, sizeof v) && strcmp(v, "b2") == 0 && sb_field(obj, "title", v, sizeof v) && strcmp(v, "t2") == 0);
        CHECK(sb_obj_next(cur, obj, sizeof obj) == NULL);
        CHECK(sb_obj_next("[{\"a\": 1", obj, sizeof obj) == NULL);        /* cut off: no object */
        CHECK(sb_obj_next("[{\"a\": \"long value here\"}]", obj, 8) != NULL && strlen(obj) == 7);   /* a small buffer truncates, stays terminated */
        CHECK(sb_obj_next(NULL, obj, sizeof obj) == NULL);
    }
    printf("%d checks, %d failed\n", runs, fails);
    return fails != 0;
}
