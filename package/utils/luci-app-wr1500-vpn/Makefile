# SPDX-License-Identifier: GPL-2.0-only

include $(TOPDIR)/rules.mk

LUCI_TITLE:=LuCI WireGuard Split-Tunneling and Fail-Closed Kill Switch UI
LUCI_DESCRIPTION:=Centralized LuCI control for Split Tunneling, Full VPN, \
	and Direct/VPN-Off modes with rule management and leak status.
LUCI_DEPENDS:=+luci-base +wr1500-vpn
LUCI_PKGARCH:=all

PKG_LICENSE:=GPL-2.0-only

ifneq ($(wildcard $(TOPDIR)/feeds/luci/luci.mk),)
include $(TOPDIR)/feeds/luci/luci.mk
endif

# call BuildPackage - OpenWrt buildroot signature
