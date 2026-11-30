#ifndef EASYMESH_PROTOCOL_H
#define EASYMESH_PROTOCOL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

struct buffer {
    uint8_t bytes[1514];
    size_t length;
};

struct item {
    uint16_t type;
    const uint8_t *value;
    size_t length;
};

static inline uint16_t get16(const uint8_t *p)
{
    return ((uint16_t)p[0] << 8) | p[1];
}

static inline void put16(uint8_t *p, uint16_t value)
{
    p[0] = value >> 8;
    p[1] = value;
}

static inline bool append(struct buffer *buffer, const void *data, size_t length)
{
    if (length > sizeof(buffer->bytes) - buffer->length)
        return false;
    if (length)
        memcpy(buffer->bytes + buffer->length, data, length);
    buffer->length += length;
    return true;
}

static inline bool add_item(struct buffer *buffer, bool wsc, uint16_t type,
                            const void *value, size_t length)
{
    uint8_t header[4];
    size_t offset = wsc ? 0 : 1;
    put16(header, type);
    put16(header + 2, length);
    return length <= UINT16_MAX && append(buffer, header + offset, 4 - offset)
        && append(buffer, value, length);
}

static inline int next_item(const uint8_t **data, size_t *length, bool wsc, struct item *item)
{
    size_t header = wsc ? 4 : 3;
    if (!*length)
        return 0;
    if (*length < header)
        return -1;
    item->type = wsc ? get16(*data) : **data;
    item->length = get16(*data + header - 2);
    item->value = *data + header;
    if (item->length > *length - header)
        return -1;
    *length -= header + item->length;
    *data += header + item->length;
    return 1;
}

static inline bool find_item(const uint8_t *data, size_t length, bool wsc,
                             uint16_t type, struct item *result)
{
    struct item item;
    bool found = false;
    int status;
    while ((status = next_item(&data, &length, wsc, &item)) > 0) {
        if (!wsc && item.type == 0)
            return item.length == 0 && found;
        if (item.type == type) {
            if (found)
                return false;
            *result = item;
            found = true;
        }
    }
    return wsc && status == 0 && found;
}

#endif
