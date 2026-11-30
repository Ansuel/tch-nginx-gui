#define _GNU_SOURCE
#include "wsc.h"

#include <errno.h>
#include <linux/if_packet.h>
#include <arpa/inet.h>
#include <net/if.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define ETH_P_1905 0x893a
#define DISCOVERY_INTERVAL 30
#define SEARCH_INTERVAL 10
#define LINK_CHECK_INTERVAL 2
enum message_type {
    TOPOLOGY_DISCOVERY = 0, TOPOLOGY_NOTIFICATION = 1, TOPOLOGY_QUERY = 2, TOPOLOGY_RESPONSE = 3,
    LINK_QUERY = 5, LINK_RESPONSE = 6, AP_SEARCH = 7, AP_RESPONSE = 8,
    AP_WSC = 9, AP_RENEW = 10, ACK = 0x8000, CAPABILITY_QUERY = 0x8001,
    CAPABILITY_REPORT = 0x8002, POLICY_CONFIG = 0x8003, CHANNEL_QUERY = 0x8004,
    CHANNEL_REPORT = 0x8005, CHANNEL_SELECTION = 0x8006, CHANNEL_SELECTION_REPLY = 0x8007,
    OPERATING_CHANNEL = 0x8008
};

static const uint8_t multicast[6] = {0x01, 0x80, 0xc2, 0, 0, 0x13};

struct operating_class {
    uint8_t id, first_channel, last_channel, step, band;
    uint16_t media_type;
};

/* Only 20 MHz operation is reported by this adapter. */
static const struct operating_class operating_classes[] = {
    {81,  1,  13, 1, 0, 0x0103},
    {115, 36,  48, 4, 1, 0x0104},
    {118, 52,  64, 4, 1, 0x0104},
    {121, 100, 144, 4, 1, 0x0104},
    {124, 149, 161, 4, 1, 0x0104},
    {125, 149, 177, 4, 1, 0x0104},
};

struct agent {
    int fd;
    struct sockaddr_ll link;
    const char *bridge, *uplink, *ap_iface, *radio_iface;
    const struct operating_class *operating_class;
    struct wsc_identity identity;
    uint8_t mac[6], radio[6], bssid[6], controller[6];
    uint8_t channel, tx_power;
    uint16_t mid, search_id;
    time_t next_discovery, next_search, expires;
    bool searching, provisioned, active;
    const char *apply;
    struct enrolment exchange;
    struct wifi_profile profile;
};

static volatile sig_atomic_t stopping;

static void stop(int signal_number)
{
    (void)signal_number;
    stopping = 1;
}

static time_t now(void)
{
    struct timespec clock;
    if (clock_gettime(CLOCK_MONOTONIC, &clock) < 0) {
        perror("clock_gettime");
        exit(1);
    }
    return clock.tv_sec;
}

static bool mac_equal(const uint8_t *left, const uint8_t *right)
{
    return memcmp(left, right, 6) == 0;
}

static bool unicast(const uint8_t *address)
{
    static const uint8_t zero[6] = {0};
    return !(address[0] & 1) && !mac_equal(address, zero);
}

static bool parse_mac(const char *value, uint8_t mac[6])
{
    unsigned octet[6];
    char extra;
    if (strlen(value) != 17 || sscanf(value, "%2x:%2x:%2x:%2x:%2x:%2x%c",
        &octet[0], &octet[1], &octet[2], &octet[3], &octet[4], &octet[5], &extra) != 6)
        return false;
    for (size_t i = 0; i < 6; ++i)
        mac[i] = octet[i];
    return unicast(mac);
}

static unsigned long stat_value(const struct agent *a, const char *field)
{
    char path[128];
    unsigned long number = 0;
    snprintf(path, sizeof(path), "/sys/class/net/%s/%s", a->uplink, field);
    FILE *stream = fopen(path, "r");
    if (stream) {
        if (fscanf(stream, "%lu", &number) != 1)
            number = 0;
        fclose(stream);
    }
    return number;
}

static bool interface_mac(int fd, const char *interface, uint8_t mac[6])
{
    struct ifreq request = {0};
    snprintf(request.ifr_name, sizeof(request.ifr_name), "%s", interface);
    if (ioctl(fd, SIOCGIFHWADDR, &request) < 0)
        return false;
    memcpy(mac, request.ifr_hwaddr.sa_data, 6);
    return unicast(mac);
}

static struct buffer message(const struct agent *a, const uint8_t *destination,
                             uint16_t type, uint16_t mid, uint8_t flags)
{
    struct buffer b = {.length = 22};
    memcpy(b.bytes, destination, 6);
    memcpy(b.bytes + 6, a->mac, 6);
    put16(b.bytes + 12, ETH_P_1905);
    put16(b.bytes + 16, type);
    put16(b.bytes + 18, mid);
    b.bytes[21] = 0x80 | flags;
    return b;
}

static void send_message(struct agent *a, struct buffer *b)
{
    if (!add_item(b, false, 0, NULL, 0))
        return;
    if (b->length < 60)
        b->length = 60;
    memcpy(a->link.sll_addr, b->bytes, 6);
    if (sendto(a->fd, b->bytes, b->length, 0, (void *)&a->link, sizeof(a->link)) < 0)
        perror("sendto IEEE 1905");
}

static void announce(struct agent *a)
{
    struct buffer b = message(a, multicast, TOPOLOGY_DISCOVERY, ++a->mid, 0);
    add_item(&b, false, 1, a->mac, 6);
    add_item(&b, false, 2, a->mac, 6);
    send_message(a, &b);
}

static void notify_topology(struct agent *a)
{
    struct buffer b = message(a, multicast, TOPOLOGY_NOTIFICATION, ++a->mid, 0x40);
    add_item(&b, false, 1, a->mac, 6);
    send_message(a, &b);
}

static void search(struct agent *a)
{
    const uint8_t role = 0, band = a->operating_class->band;
    const uint8_t agent[] = {1, 1}, controller[] = {1, 0};
    a->search_id = ++a->mid;
    a->searching = true;
    struct buffer b = message(a, multicast, AP_SEARCH, a->search_id, 0x40);
    add_item(&b, false, 1, a->mac, 6);
    add_item(&b, false, 13, &role, 1);
    add_item(&b, false, 14, &band, 1);
    add_item(&b, false, 0x80, agent, sizeof(agent));
    add_item(&b, false, 0x81, controller, sizeof(controller));
    send_message(a, &b);
}

static void add_radio(struct agent *a, struct buffer *b)
{
    uint8_t radio[] = {0, 0, 0, 0, 0, 0, 1, 1, a->operating_class->id, a->tx_power, 0};
    memcpy(radio, a->radio, 6);
    add_item(b, false, 0x85, radio, sizeof(radio));
}

static void send_m1(struct agent *a)
{
    if (!wsc_start(&a->exchange, a->mac, &a->identity)) {
        fprintf(stderr, "Could not create WSC M1\n");
        return;
    }
    a->expires = now() + SEARCH_INTERVAL;
    a->searching = false;
    struct buffer b = message(a, a->controller, AP_WSC, ++a->mid, 0);
    add_radio(a, &b);
    add_item(&b, false, 0x11, a->exchange.m1.bytes, a->exchange.m1.length);
    send_message(a, &b);
}

static void operating_channel(struct agent *a)
{
    if (!a->active)
        return;
    uint8_t report[] = {0, 0, 0, 0, 0, 0, 1, a->operating_class->id, a->channel, a->tx_power};
    memcpy(report, a->radio, 6);
    struct buffer b = message(a, a->controller, OPERATING_CHANNEL, ++a->mid, 0);
    add_item(&b, false, 0x8f, report, sizeof(report));
    send_message(a, &b);
}

struct apply_request {
    uint8_t ssid_length;
    uint8_t key_length;
    uint8_t credentials[96];
};

static bool apply_profile(struct agent *a, const struct wifi_profile *profile)
{
    struct apply_request request = {
        .ssid_length = profile->ssid_length,
        .key_length = profile->key_length,
    };
    memcpy(request.credentials, profile->ssid, profile->ssid_length);
    memcpy(request.credentials + profile->ssid_length, profile->key, profile->key_length);

    int channel[2], status = 0;
    if (pipe(channel) < 0) {
        clear_secret(&request, sizeof(request));
        return false;
    }
    pid_t child = fork();
    if (child == 0) {
        close(channel[1]);
        if (dup2(channel[0], STDIN_FILENO) < 0)
            _exit(126);
        if (channel[0] != STDIN_FILENO)
            close(channel[0]);
        close(a->fd);
        execl(a->apply, a->apply, a->ap_iface, a->bridge, (char *)NULL);
        _exit(127);
    }
    close(channel[0]);
    size_t length = 2 + profile->ssid_length + profile->key_length;
    ssize_t sent = child > 0 ? write(channel[1], &request, length) : -1;
    close(channel[1]);
    clear_secret(&request, sizeof(request));
    if (child < 0)
        return false;
    pid_t waited;
    do {
        waited = waitpid(child, &status, 0);
    } while (waited < 0 && errno == EINTR);
    return sent == (ssize_t)length && waited == child && WIFEXITED(status) && WEXITSTATUS(status) == 0;
}

static void process_m2(struct agent *a, const uint8_t *data, size_t length)
{
    struct item radio, m2;
    struct wifi_profile profile = {0};
    if (!a->exchange.private_key || now() >= a->expires
        || !find_item(data, length, false, 0x82, &radio)
        || radio.length != 6 || !mac_equal(radio.value, a->radio)
        || !find_item(data, length, false, 0x11, &m2))
        return;
    if (!wsc_verify(&a->exchange, a->mac, m2.value, m2.length, &profile)) {
        fprintf(stderr, "WSC profile rejected\n");
        return;
    }
    wsc_clear(&a->exchange);
    if (a->apply && !apply_profile(a, &profile)) {
        fprintf(stderr, "Applying WSC profile failed\n");
        clear_secret(&profile, sizeof(profile));
        a->next_search = now() + SEARCH_INTERVAL;
        return;
    }
    a->active = a->apply != NULL;
    a->provisioned = true;
    if (a->active)
        a->profile = profile;
    clear_secret(&profile, sizeof(profile));
    fprintf(stderr, "WSC profile verified%s\n", a->active ? " and applied" : " (observe mode)");
    announce(a);
    if (a->active)
        notify_topology(a);
    operating_channel(a);
}

static void send_topology(struct agent *a, const uint8_t *peer, uint16_t mid)
{
    struct buffer b = message(a, peer, TOPOLOGY_RESPONSE, mid, 0);
    const uint8_t service[] = {1, 1};
    uint8_t dev[35] = {0}, bss[47] = {0}, neighbor[13] = {0};
    memcpy(dev, a->mac, 6);
    dev[6] = a->active ? 2 : 1;
    memcpy(dev + 7, a->mac, 6);
    put16(dev + 13, stat_value(a, "speed") >= 1000 ? 1 : 0);
    size_t dev_length = 16, bss_length = 1;
    if (a->active) {
        memcpy(dev + 16, a->bssid, 6);
        put16(dev + 22, a->operating_class->media_type);
        dev[24] = 10;
        memcpy(dev + 25, a->bssid, 6);
        dev[33] = a->channel;
        dev_length = sizeof(dev);
        bss[0] = 1;
        memcpy(bss + 1, a->radio, 6);
        bss[7] = 1;
        memcpy(bss + 8, a->bssid, 6);
        bss[14] = a->profile.ssid_length;
        memcpy(bss + 15, a->profile.ssid, a->profile.ssid_length);
        bss_length = 15 + a->profile.ssid_length;
    }
    memcpy(neighbor, a->mac, 6);
    memcpy(neighbor + 6, a->controller, 6);
    neighbor[12] = 0x80; /* There is a bridge between these devices. */
    add_item(&b, false, 3, dev, dev_length);
    add_item(&b, false, 7, neighbor, sizeof(neighbor));
    add_item(&b, false, 0x80, service, sizeof(service));
    add_item(&b, false, 0x83, bss, bss_length);
    send_message(a, &b);
}

static void put32(uint8_t *p, uint32_t value)
{
    put16(p, value >> 16);
    put16(p + 2, value);
}

static void send_link(struct agent *a, const uint8_t *peer, uint16_t mid,
                      const uint8_t *data, size_t length)
{
    struct item query;
    if (!find_item(data, length, false, 8, &query)
        || (query.length != 2 && query.length != 8))
        return;
    uint8_t target = query.value[0];
    uint8_t direction = query.value[query.length - 1];
    if (target > 1 || direction > 2 || (target == 1 && query.length != 8))
        return;
    struct buffer b = message(a, peer, LINK_RESPONSE, mid, 0);
    if (target == 1 && !mac_equal(query.value + 1, a->controller)) {
        const uint8_t invalid_neighbor = 0;
        add_item(&b, false, 12, &invalid_neighbor, 1);
    } else {
        unsigned long speed = stat_value(a, "speed");
        if (!speed || speed > 10000 || stat_value(a, "carrier") != 1)
            return;
        uint8_t metric[41] = {0};
        memcpy(metric, a->mac, 6);
        memcpy(metric + 6, a->controller, 6);
        memcpy(metric + 12, a->mac, 6);
        memcpy(metric + 18, a->controller, 6);
        put16(metric + 24, speed >= 1000 ? 1 : 0);
        if (direction != 1) {
            metric[26] = 1;
            put32(metric + 27, stat_value(a, "statistics/tx_errors"));
            put32(metric + 31, stat_value(a, "statistics/tx_packets"));
            put16(metric + 35, speed);
            put16(metric + 37, 100);
            put16(metric + 39, speed);
            add_item(&b, false, 9, metric, 41);
        }
        if (direction != 0) {
            put32(metric + 26, stat_value(a, "statistics/rx_errors"));
            put32(metric + 30, stat_value(a, "statistics/rx_packets"));
            metric[34] = 255; /* RSSI is not applicable to Ethernet. */
            add_item(&b, false, 10, metric, 35);
        }
    }
    send_message(a, &b);
}

static bool is_role(const uint8_t *data, size_t length, uint8_t type, uint8_t value)
{
    struct item item;
    return find_item(data, length, false, type, &item) && item.length == 1 && item.value[0] == value;
}

static void controller_message(struct agent *a, uint16_t type, uint16_t mid,
                               const uint8_t *data, size_t length)
{
    struct item supported;
    struct buffer b;
    uint8_t byte = 0;
    switch (type) {
    case AP_RESPONSE:
        if (a->searching && mid == a->search_id && is_role(data, length, 15, 0)
            && is_role(data, length, 16, a->operating_class->band)
            && find_item(data, length, false, 0x80, &supported)
            && supported.length >= 2 && supported.value[0] == supported.length - 1
            && memchr(supported.value + 1, 0, supported.length - 1))
            send_m1(a);
        return;
    case AP_WSC:
        process_m2(a, data, length);
        return;
    case AP_RENEW:
        if ((!a->exchange.private_key || now() >= a->expires)
            && is_role(data, length, 15, 0)
            && is_role(data, length, 16, a->operating_class->band)) {
            a->provisioned = false;
            send_m1(a);
            a->next_search = now() + SEARCH_INTERVAL;
        }
        return;
    case LINK_QUERY:
        send_link(a, a->controller, mid, data, length);
        return;
    case CAPABILITY_QUERY:
        b = message(a, a->controller, CAPABILITY_REPORT, mid, 0);
        add_item(&b, false, 0xa1, &byte, 1);
        add_radio(a, &b);
        break;
    case POLICY_CONFIG:
        b = message(a, a->controller, ACK, mid, 0);
        /* Acknowledge receipt. The Ethernet agent has no steering or metrics policy support. */
        break;
    case CHANNEL_QUERY: {
        uint8_t preference[] = {0, 0, 0, 0, 0, 0, 1, a->operating_class->id, 1, a->channel, 0xf0};
        memcpy(preference, a->radio, 6);
        b = message(a, a->controller, CHANNEL_REPORT, mid, 0);
        add_item(&b, false, 0x8b, preference, sizeof(preference));
        break;
    }
    case CHANNEL_SELECTION: {
        uint8_t result[7] = {0};
        memcpy(result, a->radio, 6);
        result[6] = 2; /* Decline remote channel changes. */
        b = message(a, a->controller, CHANNEL_SELECTION_REPLY, mid, 0);
        add_item(&b, false, 0x8e, result, sizeof(result));
        break;
    }
    default:
        return;
    }
    send_message(a, &b);
    if (type == CHANNEL_SELECTION)
        operating_channel(a);
}

static void receive_message(struct agent *a)
{
    uint8_t frame[1514];
    struct sockaddr_ll sender;
    socklen_t sender_size = sizeof(sender);
    ssize_t size = recvfrom(a->fd, frame, sizeof(frame), 0, (void *)&sender, &sender_size);
    if (size < 25 || sender.sll_pkttype == PACKET_OUTGOING || !unicast(frame + 6)
        || mac_equal(frame + 6, a->mac) || get16(frame + 12) != ETH_P_1905
        || frame[14] || frame[20] || !(frame[21] & 0x80))
        return;

    bool destination_is_local = mac_equal(frame, a->mac);
    uint16_t type = get16(frame + 16), mid = get16(frame + 18);
    if (type == TOPOLOGY_QUERY && destination_is_local) {
        send_topology(a, frame + 6, mid);
        return;
    }
    if (!mac_equal(frame + 6, a->controller)
        || !(destination_is_local || (type == AP_RENEW && mac_equal(frame, multicast))))
        return;
    controller_message(a, type, mid, frame + 22, size - 22);
}

static int run(struct agent *a)
{
    struct pollfd input = {.fd = a->fd, .events = POLLIN};
    time_t next_link_check = 0;
    bool carrier = false;
    a->mid = (uint16_t)(time(NULL) ^ getpid());
    while (!stopping) {
        time_t tick = now();
        if (tick >= next_link_check) {
            bool available = stat_value(a, "carrier") == 1;
            if (available != carrier) {
                carrier = available;
                a->provisioned = false;
                a->searching = false;
                wsc_clear(&a->exchange);
                a->next_discovery = a->next_search = tick;
            }
            next_link_check = tick + LINK_CHECK_INTERVAL;
        }
        if (carrier && tick >= a->next_discovery) {
            announce(a);
            a->next_discovery = tick + DISCOVERY_INTERVAL;
        }
        if (a->exchange.private_key && tick >= a->expires)
            wsc_clear(&a->exchange);
        if (carrier && !a->provisioned && tick >= a->next_search && !a->exchange.private_key) {
            search(a);
            a->next_search = tick + SEARCH_INTERVAL;
        }
        int ready = poll(&input, 1, 500);
        if ((ready < 0 && errno != EINTR) || (input.revents & (POLLERR | POLLHUP | POLLNVAL))) {
            perror("poll IEEE 1905");
            return 1;
        }
        if (ready > 0 && (input.revents & POLLIN))
            receive_message(a);
    }
    return 0;
}

static bool interface_name(const char *name)
{
    return name && *name && *name != '.' && strlen(name) < IFNAMSIZ
        && strspn(name, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") == strlen(name);
}

static bool bridge_member(const char *bridge, const char *interface)
{
    char path[80];
    snprintf(path, sizeof(path), "/sys/class/net/%s/brif/%s", bridge, interface);
    return access(path, F_OK) == 0;
}

static int number(const char *text, int max)
{
    char *end;
    if (!*text || strspn(text, "0123456789") != strlen(text))
        return -1;
    long value = strtol(text, &end, 10);
    return *end || value > max ? -1 : (int)value;
}

static const struct operating_class *find_class(uint8_t id, uint8_t channel)
{
    for (size_t index = 0; index < sizeof(operating_classes) / sizeof(operating_classes[0]); ++index) {
        const struct operating_class *entry = &operating_classes[index];
        if (entry->id == id && channel >= entry->first_channel && channel <= entry->last_channel
            && (channel - entry->first_channel) % entry->step == 0)
            return entry;
    }
    return NULL;
}

static bool options(struct agent *a, int argc, char **argv, bool *check)
{
    const char *controller = NULL;
    int channel = -1, class_id = -1, power = -1, opt;
    a->identity.manufacturer = "Unknown vendor";
    a->identity.model = "EasyMesh";
    while ((opt = getopt(argc, argv, "c:b:u:a:r:C:O:P:m:M:x:n")) != -1) {
        switch (opt) {
        case 'c': controller = optarg; break;
        case 'b': a->bridge = optarg; break;
        case 'u': a->uplink = optarg; break;
        case 'a': a->ap_iface = optarg; break;
        case 'r': a->radio_iface = optarg; break;
        case 'C': channel = number(optarg, 255); break;
        case 'O': class_id = number(optarg, 255); break;
        case 'P': power = number(optarg, 63); break;
        case 'm': a->identity.manufacturer = optarg; break;
        case 'M': a->identity.model = optarg; break;
        case 'x': a->apply = optarg; break;
        case 'n': *check = true; break;
        default: return false;
        }
    }
    if (!a->radio_iface)
        a->radio_iface = a->ap_iface;
    if (optind != argc || !controller || !parse_mac(controller, a->controller)
        || !interface_name(a->bridge) || !interface_name(a->uplink) || !interface_name(a->ap_iface)
        || !interface_name(a->radio_iface) || !strcmp(a->uplink, a->ap_iface)
        || class_id < 0 || channel < 0 || power < 0 || !*a->identity.model || !*a->identity.manufacturer
        || (a->apply && a->apply[0] != '/'))
        return false;
    a->channel = channel;
    a->tx_power = power;
    a->operating_class = find_class(class_id, a->channel);
    if (!a->operating_class)
        return false;
    a->identity.rf_band = 1 << a->operating_class->band;
    return true;
}

int main(int argc, char **argv)
{
    struct agent a = {0};
    bool check = false;
    if (!options(&a, argc, argv, &check)) {
        fprintf(stderr, "Usage: %s -c CONTROLLER_AL_MAC -b BRIDGE -u LAN_ETHERNET -a AP_INTERFACE\n"
            "       -O OPERATING_CLASS -C CHANNEL -P TX_DBM [-r RADIO_INTERFACE] [-m MANUFACTURER]\n"
            "       [-M MODEL] [-x ABSOLUTE_APPLY_HELPER] [-n]\n", argv[0]);
        return 2;
    }
    if (a.apply && access(a.apply, X_OK) < 0) {
        perror("apply helper");
        return 2;
    }
    if (!bridge_member(a.bridge, a.uplink) || (a.apply && !bridge_member(a.bridge, a.ap_iface))) {
        fprintf(stderr, "Invalid Ethernet or fronthaul bridge membership\n");
        return 2;
    }

    const struct rlimit no_core = {0, 0};
    if (setrlimit(RLIMIT_CORE, &no_core) < 0) {
        perror("setrlimit");
        return 1;
    }
    umask(077);
    signal(SIGINT, stop);
    signal(SIGTERM, stop);
    signal(SIGPIPE, SIG_IGN);
    a.fd = socket(AF_PACKET, SOCK_RAW | SOCK_CLOEXEC, htons(ETH_P_1905));
    a.link.sll_family = AF_PACKET;
    a.link.sll_protocol = htons(ETH_P_1905);
    a.link.sll_ifindex = if_nametoindex(a.bridge);
    a.link.sll_halen = 6;
    if (a.fd < 0 || !a.link.sll_ifindex || !interface_mac(a.fd, a.bridge, a.mac)
        || !interface_mac(a.fd, a.radio_iface, a.radio) || !interface_mac(a.fd, a.ap_iface, a.bssid)
        || bind(a.fd, (void *)&a.link, sizeof(a.link)) < 0) {
        perror("open IEEE 1905 or resolve interface MAC");
        return 1;
    }
    if (check) {
        close(a.fd);
        puts("EasyMesh Ethernet interfaces and raw socket verified");
        return 0;
    }
    struct packet_mreq group = {.mr_ifindex = a.link.sll_ifindex, .mr_type = PACKET_MR_MULTICAST, .mr_alen = 6};
    memcpy(group.mr_address, multicast, 6);
    if (setsockopt(a.fd, SOL_PACKET, PACKET_ADD_MEMBERSHIP, &group, sizeof(group)) < 0) {
        perror("join IEEE 1905 multicast");
        close(a.fd);
        return 1;
    }
    int result = run(&a);
    wsc_clear(&a.exchange);
    clear_secret(&a.profile, sizeof(a.profile));
    close(a.fd);
    return result;
}
