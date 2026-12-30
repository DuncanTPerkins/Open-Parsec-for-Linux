// PID 1 for the disposable VM in worker.sh.
#define _GNU_SOURCE
#include <linux/capability.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/reboot.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

static void finish(int ok, int line) {
    printf("Worker VM %s at line %d\n", ok ? "PASSED" : "FAILED", line);
    fflush(stdout);
    reboot(RB_POWER_OFF);
    _exit(1);
}
#define CHECK(expr) do { if (!(expr)) finish(0, __LINE__); } while (0)

static int has(int pid, const char *field) {
    char path[100], line[512];
    snprintf(path, sizeof path, "/proc/%d/status", pid);
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    int found = 0;
    while (fgets(line, sizeof line, f))
        if (!strncmp(line, field, strlen(field))) found = 1;
    fclose(f);
    return found;
}

static void exercise(int portal) {
    setenv("OPEN_PARSEC_PORTAL_CAPTURE", portal ? "1" : "0", 1);
    pid_t worker = fork();
    CHECK(worker >= 0);
    if (!worker) {
        for (int i = 0; i <= CAP_LAST_CAP; i++) {
            if (i != CAP_SYS_ADMIN && i != CAP_SETUID && i != CAP_SETGID)
                CHECK(prctl(PR_CAPBSET_DROP, i, 0, 0, 0) == 0);
        }
        CHECK(prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0);
        execl("/host", "open-parsecd", "--encoder", "software", NULL);
        _exit(2);
    }
    for (int i = 0; i < 150 && !has(worker, "Uid:\t1000\t1000\t1000\t1000"); i++)
        usleep(50000);
    usleep(300000);
    CHECK(has(worker, "Uid:\t1000\t1000\t1000\t1000"));
    CHECK(has(worker, "Gid:\t1000\t1000\t1000\t1000"));
    CHECK(has(worker, "CapEff:\t0000000000000000"));
    CHECK(has(worker, "CapPrm:\t0000000000000000"));
    CHECK(has(worker, "NoNewPrivs:\t1"));
    char path[128];
    snprintf(path, sizeof path, "/proc/%d/task/%d/children", worker, worker);
    FILE *children = fopen(path, "r");
    CHECK(children);
    int child = -1;
    int count = fscanf(children, "%d", &child);
    fclose(children);
    if (portal) {
        CHECK(count != 1);
    } else {
        CHECK(count == 1 && child > 1);
        CHECK(has(child, "CapEff:\t0000000000200000"));
        CHECK(has(child, "Seccomp:\t2"));
    }
    int sock = socket(AF_UNIX, SOCK_STREAM, 0);
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = "/run/lowlatd/session"};
    CHECK(connect(sock, (void *)&addr, sizeof addr) == 0);
    struct ucred peer = {0};
    socklen_t len = sizeof peer;
    CHECK(getsockopt(sock, SOL_SOCKET, SO_PEERCRED, &peer, &len) == 0);
    CHECK(peer.uid == 0 && peer.pid == worker);
    const char hello[] = "{\"version\":1,\"role\":\"tray\",\"can\":[]}";
    unsigned size = sizeof hello - 1;
    CHECK(write(sock, &size, sizeof size) == sizeof size);
    CHECK(write(sock, hello, size) == size);
    struct timeval limit = {.tv_sec=5};
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit);
    char packet[32768];
    CHECK(recv(sock, &size, sizeof size, MSG_WAITALL) == sizeof size && size < sizeof packet);
    CHECK(recv(sock, packet, size, MSG_WAITALL) == size);
    packet[size] = 0;
    CHECK(strstr(packet, "\"telemetry\"") && !strstr(packet, "fixture-secret"));
    close(sock);
    printf("Verified %s worker and local telemetry\n", portal ? "portal" : "brokered");
    if (portal) kill(worker, SIGTERM);
    else CHECK(kill(child, SIGKILL) == 0);
    int status;
    CHECK(waitpid(worker, &status, 0) == worker);
    if (!portal) CHECK(WIFEXITED(status) && WEXITSTATUS(status) == 1);
}

int main(int argc, char **argv) {
    if (getpid() != 1 || argc != 2 || strcmp(argv[1], "open-parsec-test")) return 1;
    CHECK(mount("proc", "/proc", "proc", 0, NULL) == 0);
    CHECK(mount("devtmpfs", "/dev", "devtmpfs", 0, NULL) == 0);
    setenv("CREDENTIALS_DIRECTORY", "/run/credentials", 1);
    setenv("OPEN_PARSEC_OWNER_UID", "1000", 1);
    setenv("KESSEL_WS_SERVER", "wss://127.0.0.1:1", 1);
    setenv("LOWLAT_STUN", "", 1);
    exercise(0);
    exercise(1);
    finish(1, __LINE__);
}
