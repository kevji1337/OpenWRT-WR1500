# SPDX-License-Identifier: GPL-2.0-only

include $(TOPDIR)/rules.mk

PKG_NAME:=wr1500-vpn
PKG_VERSION:=1.0.0
PKG_RELEASE:=1
PKG_LICENSE:=GPL-2.0-only

include $(INCLUDE_DIR)/package.mk

define Package/wr1500-vpn
  SECTION:=net
  CATEGORY:=Network
  SUBMENU:=Routing and Redirection
  TITLE:=Unified WireGuard Split-Tunneling and Fail-Closed Kill Switch
  PKGARCH:=all
  DEPENDS:=+kmod-wireguard +wireguard-tools +dnsmasq-full +ip-full \
	+kmod-nft-core +kmod-nft-nat +kmod-nf-nat +nftables-json +ucode \
	+ucode-mod-fs +ucode-mod-uci +kmod-nf-conntrack
endef

define Package/wr1500-vpn/description
  Unified fail-closed WireGuard policy routing, split-DNS (via dnsmasq-full
  nftset), and independent nftables Kill Switch for Cudy WR1500 V1.0.
  Supports Split Tunneling, Full VPN, and Direct/VPN-Off operational modes.
endef

define Package/wr1500-vpn/conffiles
/etc/config/wr1500_vpn
endef

define Build/Compile
endef

define Package/wr1500-vpn/install
	$(INSTALL_DIR) $(1)/etc/config $(1)/etc/init.d $(1)/etc/hotplug.d/iface \
		$(1)/etc/uci-defaults $(1)/usr/libexec/wr1500-vpn \
		$(1)/usr/share/rpcd/ucode
	$(INSTALL_CONF) ./files/wr1500_vpn.config $(1)/etc/config/wr1500_vpn
	$(INSTALL_BIN) ./files/wr1500-vpn.init $(1)/etc/init.d/wr1500-vpn
	$(INSTALL_DATA) ./files/30-wr1500-vpn.hotplug $(1)/etc/hotplug.d/iface/30-wr1500-vpn
	$(INSTALL_DATA) ./files/95-wr1500-vpn.uci-defaults $(1)/etc/uci-defaults/95-wr1500-vpn
	$(INSTALL_DATA) ./files/punycode.awk $(1)/usr/libexec/wr1500-vpn/punycode.awk
	$(INSTALL_BIN) ./files/apply.sh $(1)/usr/libexec/wr1500-vpn/apply.sh
	$(INSTALL_DATA) ./files/wr1500_vpn.uc $(1)/usr/share/rpcd/ucode/wr1500_vpn.uc
endef

$(eval $(call BuildPackage,wr1500-vpn))
