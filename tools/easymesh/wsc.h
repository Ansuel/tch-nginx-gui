#ifndef EASYMESH_WSC_H
#define EASYMESH_WSC_H

#include "protocol.h"

typedef struct bignum_st BIGNUM;

struct enrolment {
    BIGNUM *private_key;
    struct buffer m1;
    uint8_t nonce[16];
};

struct wifi_profile {
    uint8_t ssid[32];
    uint8_t key[64];
    size_t ssid_length;
    size_t key_length;
};

struct wsc_identity {
    const char *manufacturer;
    const char *model;
    uint8_t rf_band;
};

void wsc_clear(struct enrolment *exchange);
void clear_secret(void *memory, size_t size);
bool wsc_start(struct enrolment *exchange, const uint8_t agent[6],
               const struct wsc_identity *identity);
bool wsc_verify(const struct enrolment *exchange, const uint8_t agent[6],
                const uint8_t *m2, size_t length, struct wifi_profile *profile);

#endif
