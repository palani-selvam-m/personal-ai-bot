#!/bin/bash
# Once, on a new Ubuntu server: spare memory, the web ports, and Docker. Safe to run again.
#   bash docker/prepare-server.sh
set -euo pipefail

if [[ "$(sudo swapon --show)" != *"/swapfile"* ]]; then
    echo "== Spare memory on the disk (2 GB)"
    sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
    sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
    grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

# Oracle's Ubuntu refuses everything but SSH, whatever its page says. Before Docker, so that only
# these rules are saved.
if [ -f /etc/iptables/rules.v4 ] && ! sudo grep -q 'dport 443' /etc/iptables/rules.v4; then
    echo "== Opening ports 80 and 443"
    for port in 80 443; do sudo iptables -I INPUT -p tcp --dport $port -j ACCEPT; done
    sudo iptables -I INPUT -p udp --dport 443 -j ACCEPT
    sudo netfilter-persistent save
fi

if ! command -v docker >/dev/null; then
    echo "== Docker"
    # A new server updates itself at first, and only one of the two can go at a time.
    wait="-o DPkg::Lock::Timeout=600"
    until sudo apt-get $wait update -q; do sleep 5; done
    sudo apt-get $wait install -yq docker.io docker-compose-v2 docker-buildx
fi
sudo usermod -aG docker "$USER"
echo "Done. Now type: exit    and sign in again, so that you may use Docker."
