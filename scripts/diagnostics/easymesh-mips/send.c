/* Send one IEEE 1905 diagnostic frame on big-endian Linux MIPS o32. */
typedef unsigned char u8;

#define AF_PACKET 17
#define SOCK_RAW 3
#define ETH_P_1905 0x893a
#define SYS_READ 4003
#define SYS_SOCKET 4183
#define SYS_SENDTO 4180
#define EINTR 4

struct packet_address {
    unsigned short family;
    unsigned short protocol;
    int ifindex;
    unsigned short hardware_type;
    u8 packet_type;
    u8 address_length;
    u8 address[8];
};

__asm__(".text\n"
        ".globl _start\n"
        "_start:\n"
        "lw $a0, 0($sp)\n"
        "addiu $a1, $sp, 4\n"
        "addiu $sp, $sp, -32\n"
        "jal run_probe\n"
        "nop\n"
        "move $a0, $v0\n"
        "li $v0, 4001\n"
        "syscall\n");

static long system_call(long call, long arg0, long arg1, long arg2,
                        long arg3, long arg4, long arg5)
{
    register long result __asm__("$2") = call;
    register long a0 __asm__("$4") = arg0;
    register long a1 __asm__("$5") = arg1;
    register long a2 __asm__("$6") = arg2;
    register long error __asm__("$7") = arg3;

    /* The fifth and sixth MIPS o32 syscall arguments are passed on the stack. */
    __asm__ volatile(
        "addiu $sp, $sp, -32\n"
        "sw %[arg4], 16($sp)\n"
        "sw %[arg5], 20($sp)\n"
        "syscall\n"
        "addiu $sp, $sp, 32"
        : "+r"(result), "+r"(error)
        : "r"(a0), "r"(a1), "r"(a2), [arg4] "r"(arg4), [arg5] "r"(arg5)
        : "$1", "$3", "$8", "$9", "$10", "$11", "$12", "$13", "$14", "$15",
          "$24", "$25", "hi", "lo", "memory");
    return error ? -result : result;
}

int run_probe(int argc, char **argv)
{
    struct packet_address destination = {
        .family = AF_PACKET,
        .protocol = ETH_P_1905,
        .address_length = 6,
    };
    const char *cursor;
    long fd;
    int index;
    u8 frame[1515];
    long used = 0;

    if (argc != 2)
        return 2;
    for (cursor = argv[1]; *cursor; ++cursor) {
        if (*cursor < '0' || *cursor > '9' || destination.ifindex > 100000)
            return 2;
        destination.ifindex = 10 * destination.ifindex + (*cursor - '0');
    }
    if (!destination.ifindex)
        return 2;
    while (used < (long)sizeof(frame)) {
        long count = system_call(SYS_READ, 0, (long)(frame + used), sizeof(frame) - used, 0, 0, 0);
        if (count == -EINTR)
            continue;
        if (count < 0)
            return 100 - count;
        if (!count)
            break;
        used += count;
    }
    if (used < 60 || used > 1514 || frame[12] != 0x89 || frame[13] != 0x3a)
        return 4;
    for (index = 0; index < 6; ++index)
        destination.address[index] = frame[index];
    fd = system_call(SYS_SOCKET, AF_PACKET, SOCK_RAW, ETH_P_1905, 0, 0, 0);
    if (fd < 0)
        return 10;
    if (system_call(SYS_SENDTO, fd, (long)frame, used, 0,
                    (long)&destination, sizeof(destination)) != used)
        return 11;
    return 0;
}
