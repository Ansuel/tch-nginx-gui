#include "wsc.h"

/* Functions exported by the target's OpenSSL 1.0 libcrypto. */
typedef struct bignum_ctx BN_CTX;
typedef struct env_md_st EVP_MD;
typedef struct evp_cipher_st EVP_CIPHER;
typedef struct evp_cipher_ctx_st EVP_CIPHER_CTX;
extern BIGNUM *BN_new(void);
extern void BN_free(BIGNUM *);
extern void BN_clear_free(BIGNUM *);
extern int BN_set_word(BIGNUM *, unsigned long);
extern int BN_num_bits(const BIGNUM *);
extern int BN_bn2bin(const BIGNUM *, unsigned char *);
extern int BN_hex2bn(BIGNUM **, const char *);
extern BIGNUM *BN_bin2bn(const unsigned char *, int, BIGNUM *);
extern BN_CTX *BN_CTX_new(void);
extern void BN_CTX_free(BN_CTX *);
extern int BN_cmp(const BIGNUM *, const BIGNUM *);
extern int BN_sub_word(BIGNUM *, unsigned long);
extern int BN_rshift1(BIGNUM *, const BIGNUM *);
extern int BN_mod_exp_mont_consttime(BIGNUM *, const BIGNUM *, const BIGNUM *,
                                    const BIGNUM *, BN_CTX *, void *);
extern int RAND_bytes(unsigned char *, int);
extern const EVP_MD *EVP_sha256(void);
extern unsigned char *SHA1(const unsigned char *, size_t, unsigned char *);
extern unsigned char *SHA256(const unsigned char *, size_t, unsigned char *);
extern unsigned char *HMAC(const EVP_MD *, const void *, int,
                           const unsigned char *, size_t, unsigned char *, unsigned int *);
extern int CRYPTO_memcmp(const void *, const void *, size_t);
extern void OPENSSL_cleanse(void *, size_t);
extern EVP_CIPHER_CTX *EVP_CIPHER_CTX_new(void);
extern void EVP_CIPHER_CTX_free(EVP_CIPHER_CTX *);
extern const EVP_CIPHER *EVP_aes_128_cbc(void);
extern int EVP_DecryptInit_ex(EVP_CIPHER_CTX *, const EVP_CIPHER *, void *,
                              const unsigned char *, const unsigned char *);
extern int EVP_DecryptUpdate(EVP_CIPHER_CTX *, unsigned char *, int *,
                             const unsigned char *, int);
extern int EVP_DecryptFinal_ex(EVP_CIPHER_CTX *, unsigned char *, int *);

static const char group5[] =
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F1437"
    "4FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7E"
    "DEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF05"
    "98DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB"
    "9ED529077096966D670C354E4ABC9804F1746C08CA237327FFFFFFFFFFFFFFFF";

void clear_secret(void *memory, size_t size)
{
    OPENSSL_cleanse(memory, size);
}

void wsc_clear(struct enrolment *exchange)
{
    BN_clear_free(exchange->private_key);
    clear_secret(exchange, sizeof(*exchange));
}

static bool public_key(const BIGNUM *private_key, uint8_t output[192])
{
    BN_CTX *context = BN_CTX_new();
    BIGNUM *prime = NULL, *base = BN_new(), *result = BN_new();
    bool ok = context && base && result && BN_hex2bn(&prime, group5)
        && BN_set_word(base, 2)
        && BN_mod_exp_mont_consttime(result, base, private_key, prime, context, NULL);
    if (ok) {
        int length = (BN_num_bits(result) + 7) / 8;
        memset(output, 0, 192 - length);
        ok = BN_bn2bin(result, output + 192 - length) == length;
    }
    BN_free(prime);
    BN_free(base);
    BN_free(result);
    BN_CTX_free(context);
    return ok;
}

static size_t text_length(const char *text, size_t limit)
{
    const char *end = text;
    while (limit-- && *end)
        ++end;
    return end - text;
}

bool wsc_start(struct enrolment *exchange, const uint8_t agent[6],
               const struct wsc_identity *identity)
{
    uint8_t random[32], uuid[16], pub[192];
    char device_id[13];
    const char hex[] = "0123456789abcdef";
    struct buffer *m1 = &exchange->m1;
    wsc_clear(exchange);
    if (RAND_bytes(random, sizeof(random)) != 1)
        return false;
    random[0] |= 0x80;
    exchange->private_key = BN_bin2bn(random, sizeof(random), NULL);
    clear_secret(random, sizeof(random));
    if (!exchange->private_key || RAND_bytes(exchange->nonce, 16) != 1
        || !public_key(exchange->private_key, pub)) {
        wsc_clear(exchange);
        return false;
    }
    /* WPS UUID derived from this radio's stable AL address (UUID v5). */
    static const uint8_t ns[] = {0x6b,0xa7,0xb8,0x10,0x9d,0xad,0x11,0xd1,
                                 0x80,0xb4,0x00,0xc0,0x4f,0xd4,0x30,0xc8};
    uint8_t uuid_name[22], digest[20];
    memcpy(uuid_name, ns, 16);
    memcpy(uuid_name + 16, agent, 6);
    if (!SHA1(uuid_name, sizeof(uuid_name), digest)) {
        wsc_clear(exchange);
        return false;
    }
    memcpy(uuid, digest, sizeof(uuid));
    uuid[6] = (uuid[6] & 15) | 0x50;
    uuid[8] = (uuid[8] & 63) | 0x80;
    for (size_t index = 0; index < 6; ++index) {
        device_id[index * 2] = hex[agent[index] >> 4];
        device_id[index * 2 + 1] = hex[agent[index] & 15];
    }
    device_id[12] = 0;

#define ATTR(type, value, size) add_item(m1, true, type, value, size)
#define LITERAL(type, value) ATTR(type, value, sizeof(value) - 1)
    bool ok = LITERAL(0x104a, "\x10") && LITERAL(0x1022, "\x04")
        && ATTR(0x1047, uuid, sizeof(uuid)) && ATTR(0x1020, agent, 6)
        && ATTR(0x101a, exchange->nonce, 16) && ATTR(0x1032, pub, sizeof(pub))
        && LITERAL(0x1004, "\x00\x21") && LITERAL(0x1010, "\x00\x09")
        && LITERAL(0x100d, "\x01") && LITERAL(0x1008, "\x06\x80")
        && LITERAL(0x1044, "\x01")
        && ATTR(0x1021, identity->manufacturer, text_length(identity->manufacturer, 64))
        && ATTR(0x1023, identity->model, text_length(identity->model, 32))
        && ATTR(0x1024, identity->model, text_length(identity->model, 32))
        && LITERAL(0x1042, device_id)
        && LITERAL(0x1054, "\x00\x06\x00\x50\xf2\x00\x00\x01")
        && ATTR(0x1011, identity->model, text_length(identity->model, 32))
        && ATTR(0x103c, &identity->rf_band, 1)
        && LITERAL(0x1002, "\x00\x00") && LITERAL(0x1012, "\x00\x04")
        && LITERAL(0x1009, "\x00\x00") && LITERAL(0x102d, "\x80\x00\x00\x01")
        && LITERAL(0x1049, "\x00\x37\x2a\x00\x01\x20");
#undef LITERAL
#undef ATTR
    if (!ok)
        wsc_clear(exchange);
    return ok;
}

static bool shared_secret(const struct enrolment *exchange, const struct item *peer,
                          uint8_t secret[192], int *length)
{
    BN_CTX *context = BN_CTX_new();
    BIGNUM *prime = NULL, *limit = BN_new(), *one = BN_new(), *result = BN_new();
    BIGNUM *public = BN_bin2bn(peer->value, peer->length, NULL);
    bool ok = context && limit && one && result && public && BN_hex2bn(&prime, group5)
        && BN_set_word(one, 1) && BN_cmp(public, one) > 0
        && BN_hex2bn(&limit, group5) && BN_sub_word(limit, 1) && BN_cmp(public, limit) < 0
        && BN_rshift1(limit, limit)
        && BN_mod_exp_mont_consttime(result, public, limit, prime, context, NULL)
        && BN_cmp(result, one) == 0
        && BN_mod_exp_mont_consttime(result, public, exchange->private_key, prime, context, NULL);
    if (ok) {
        *length = (BN_num_bits(result) + 7) / 8;
        memset(secret, 0, 192 - *length);
        ok = BN_bn2bin(result, secret + 192 - *length) == *length;
    }
    BN_free(prime);
    BN_free(limit);
    BN_free(one);
    BN_clear_free(result);
    BN_free(public);
    BN_CTX_free(context);
    return ok;
}

static bool derive(const uint8_t *secret, size_t length, const uint8_t nonces[38],
                   uint8_t keys[64])
{
    uint8_t digest[32], kdk[32];
    uint8_t input[] = "\0\0\0\1Wi-Fi Easy and Secure Key Derivation\0\0\2\x80";
    bool ok = SHA256(secret, length, digest)
        && HMAC(EVP_sha256(), digest, 32, nonces, 38, kdk, NULL)
        && HMAC(EVP_sha256(), kdk, 32, input, sizeof(input) - 1, keys, NULL);
    input[3] = 2;
    ok = ok && HMAC(EVP_sha256(), kdk, 32, input, sizeof(input) - 1, keys + 32, NULL);
    clear_secret(digest, sizeof(digest));
    clear_secret(kdk, sizeof(kdk));
    return ok;
}

static bool attribute(const uint8_t *data, size_t length, uint16_t type,
                      size_t expected, struct item *item)
{
    return find_item(data, length, true, type, item) && item->length == expected;
}

static bool fronthaul_only(const struct item *ext)
{
    if (ext->length < 3 || memcmp(ext->value, "\x00\x37\x2a", 3))
        return false;
    const uint8_t *value = ext->value + 3;
    size_t remaining = ext->length - 3;
    bool fronthaul = false;
    while (remaining >= 2) {
        size_t length = value[1];
        if (length > remaining - 2)
            return false;
        if (value[0] == 6) {
            if (fronthaul || length != 1 || (value[2] & 0x70) != 0x20)
                return false;
            fronthaul = true;
        }
        value += length + 2;
        remaining -= length + 2;
    }
    return fronthaul && !remaining;
}

static bool read_profile(const uint8_t keys[64], const uint8_t *plain, size_t length,
                         struct wifi_profile *profile)
{
    struct item wrap, auth, enc, ext, ssid, key;
    uint8_t hash[32] = {0};
    bool ok = length >= 12 && get16(plain + length - 12) == 0x101e
        && attribute(plain, length, 0x101e, 8, &wrap)
        && HMAC(EVP_sha256(), keys, 32, plain, length - 12, hash, NULL)
        && CRYPTO_memcmp(hash, wrap.value, 8) == 0
        && attribute(plain, length, 0x1003, 2, &auth) && get16(auth.value) == 0x0020
        && attribute(plain, length, 0x100f, 2, &enc) && get16(enc.value) == 0x0008
        && find_item(plain, length, true, 0x1049, &ext) && fronthaul_only(&ext)
        && find_item(plain, length, true, 0x1045, &ssid)
        && ssid.length > 0 && ssid.length <= sizeof(profile->ssid)
        && find_item(plain, length, true, 0x1027, &key)
        && key.length >= 8 && key.length <= sizeof(profile->key);
    clear_secret(hash, sizeof(hash));
    if (!ok)
        return false;
    for (size_t i = 0; i < ssid.length; ++i)
        if (ssid.value[i] < 32 || ssid.value[i] == 127)
            return false;
    for (size_t i = 0; i < key.length; ++i) {
        uint8_t c = key.value[i];
        if (c < 32 || c > 126 || (key.length == 64 && !((c >= '0' && c <= '9')
            || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))))
            return false;
    }
    memcpy(profile->ssid, ssid.value, ssid.length);
    memcpy(profile->key, key.value, key.length);
    profile->ssid_length = ssid.length;
    profile->key_length = key.length;
    return true;
}

bool wsc_verify(const struct enrolment *exchange, const uint8_t agent[6],
                const uint8_t *m2, size_t length, struct wifi_profile *profile)
{
    struct item type, enonce, rnonce, pub, auth, encrypted;
    uint8_t nonces[38], secret[192], keys[64], hash[32], plain[1514];
    struct buffer authenticated = {0};
    int secret_length = 0, part = 0, final = 0;
    bool ok = false;
    if (!exchange->private_key || length < 12 || get16(m2 + length - 12) != 0x1005
        || !attribute(m2, length, 0x1022, 1, &type) || type.value[0] != 5
        || !attribute(m2, length, 0x101a, 16, &enonce) || memcmp(enonce.value, exchange->nonce, 16)
        || !attribute(m2, length, 0x1039, 16, &rnonce)
        || !find_item(m2, length, true, 0x1032, &pub) || !pub.length || pub.length > 192
        || !attribute(m2, length, 0x1005, 8, &auth)
        || !find_item(m2, length, true, 0x1018, &encrypted)
        || encrypted.length < 32 || encrypted.length > sizeof(plain) || encrypted.length % 16
        || !append(&authenticated, exchange->m1.bytes, exchange->m1.length)
        || !append(&authenticated, m2, length - 12))
        return false;

    memcpy(nonces, exchange->nonce, 16);
    memcpy(nonces + 16, agent, 6);
    memcpy(nonces + 22, rnonce.value, 16);
    if (!shared_secret(exchange, &pub, secret, &secret_length))
        goto out;

    for (int padding = 0; padding < 2; ++padding) {
        size_t skip = padding ? 192 - secret_length : 0;
        if (derive(secret + skip, 192 - skip, nonces, keys)
            && HMAC(EVP_sha256(), keys, 32, authenticated.bytes, authenticated.length, hash, NULL)
            && CRYPTO_memcmp(hash, auth.value, 8) == 0) {
            EVP_CIPHER_CTX *ctx = EVP_CIPHER_CTX_new();
            ok = ctx && EVP_DecryptInit_ex(ctx, EVP_aes_128_cbc(), NULL, keys + 32, encrypted.value)
                && EVP_DecryptUpdate(ctx, plain, &part, encrypted.value + 16, encrypted.length - 16)
                && EVP_DecryptFinal_ex(ctx, plain + part, &final)
                && read_profile(keys, plain, part + final, profile);
            EVP_CIPHER_CTX_free(ctx);
            break;
        }
    }

out:
    clear_secret(secret, sizeof(secret));
    clear_secret(keys, sizeof(keys));
    clear_secret(hash, sizeof(hash));
    clear_secret(plain, sizeof(plain));
    return ok;
}
