CC = mips-openwrt-linux-uclibc-gcc
CFLAGS ?= -Os -Wall -Wextra -Werror
LDLIBS ?= -lcrypto -lrt
INSTALL ?= install
STRIP ?= mips-openwrt-linux-uclibc-strip
TAR ?= tar
PACKAGE ?= easymesh-mips-be-uclibc.tar.gz

all: easymesh-agent

easymesh-agent: agent.c wsc.c wsc.h protocol.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c99 $(LDFLAGS) -o $@ agent.c wsc.c $(LDLIBS)

install: easymesh-agent
	test -n "$(DESTDIR)"
	$(INSTALL) -d "$(DESTDIR)/usr/sbin" "$(DESTDIR)/usr/libexec" "$(DESTDIR)/etc/init.d" "$(DESTDIR)/etc/config"
	$(INSTALL) -m 0755 easymesh-agent "$(DESTDIR)/usr/sbin/easymesh-agent"
	$(INSTALL) -m 0755 apply.lua "$(DESTDIR)/usr/libexec/easymesh-apply"
	$(INSTALL) -m 0755 easymesh-agent.init "$(DESTDIR)/etc/init.d/easymesh-agent"
	test -e "$(DESTDIR)/etc/config/easymesh_agent" || $(INSTALL) -m 0600 easymesh_agent.conf "$(DESTDIR)/etc/config/easymesh_agent"

package: easymesh-agent
	set -e; stage=$$(mktemp -d); trap 'rm -rf "$$stage"' EXIT; \
		$(MAKE) install DESTDIR="$$stage"; \
		$(STRIP) --strip-unneeded "$$stage/usr/sbin/easymesh-agent"; \
		$(TAR) --format=ustar --mtime=@0 --owner=0 --group=0 --numeric-owner \
			-cf "$$stage/archive.tar" -C "$$stage" \
			usr/sbin/easymesh-agent usr/libexec/easymesh-apply \
			etc/init.d/easymesh-agent etc/config/easymesh_agent; \
		gzip -n -9 -c "$$stage/archive.tar" > "$(PACKAGE)"

clean:
	rm -f easymesh-agent

.PHONY: all install package clean
