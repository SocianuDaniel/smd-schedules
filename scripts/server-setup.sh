#!/bin/bash
# Prepara un VPS Ubuntu appena creato (da lanciare come root, UNA volta).
#   curl ... oppure copia il file sul server e poi:  bash server-setup.sh
#
# Cosa fa: aggiornamenti, utente "deploy" con sudo e la tua chiave SSH,
# accesso SSH solo con chiave, firewall (22/80/443), fail2ban, swap,
# aggiornamenti di sicurezza automatici, Docker.
#
# PRIMA di lanciarlo: da un terminale tuo, verifica che l'accesso con chiave
# funzioni (ssh root@IP senza password). Lo script rifiuta di continuare se
# non trova una chiave autorizzata, per non lasciarti fuori dal server.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Lancialo con sudo: sudo bash server-setup.sh" >&2; exit 1; }
USER_NAME="${1:-deploy}"
SWAP_GB="${SWAP_GB:-2}"

# La chiave SSH autorizzata: quella di root, oppure dell'utente con cui
# sei entrato (alcuni provider usano "ubuntu").
KEYS=""
for f in /root/.ssh/authorized_keys "/home/${SUDO_USER:-nessuno}/.ssh/authorized_keys"; do
    if [ -s "$f" ]; then KEYS="$f"; break; fi
done
if [ -z "$KEYS" ]; then
    echo "Nessuna chiave SSH autorizzata trovata." >&2
    echo "Aggiungi la tua chiave dal pannello del provider e riprova." >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get upgrade -y
apt-get install -y ufw fail2ban unattended-upgrades ca-certificates curl git

# Utente non root con la stessa chiave
if ! id "$USER_NAME" >/dev/null 2>&1; then
    adduser --disabled-password --gecos "" "$USER_NAME"
fi
usermod -aG sudo "$USER_NAME"
install -d -m 700 -o "$USER_NAME" -g "$USER_NAME" "/home/$USER_NAME/.ssh"
install -m 600 -o "$USER_NAME" -g "$USER_NAME" \
    "$KEYS" "/home/$USER_NAME/.ssh/authorized_keys"
# sudo senza password solo per questo utente: l'accesso e' gia' protetto
# dalla chiave, e senza password il login con chiave basta per amministrare.
echo "$USER_NAME ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-$USER_NAME"
chmod 440 "/etc/sudoers.d/90-$USER_NAME"

# SSH: niente password, niente root
cat > /etc/ssh/sshd_config.d/99-hardening.conf <<'EOF'
PasswordAuthentication no
PermitRootLogin no
KbdInteractiveAuthentication no
EOF
sshd -t && systemctl reload ssh

# Firewall
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

systemctl enable --now fail2ban
dpkg-reconfigure -f noninteractive unattended-upgrades

# Swap
if ! swapon --show | grep -q .; then
    fallocate -l "${SWAP_GB}G" /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    echo "/swapfile none swap sw 0 0" >> /etc/fstab
    echo "vm.swappiness=10" > /etc/sysctl.d/99-swappiness.conf
    sysctl -p /etc/sysctl.d/99-swappiness.conf
fi

# Docker (pacchetti di Ubuntu)
apt-get install -y docker.io docker-compose-v2
systemctl enable --now docker
usermod -aG docker "$USER_NAME"

echo
echo "Fatto. NON chiudere questa sessione: da un altro terminale prova"
echo "    ssh $USER_NAME@IP_DEL_SERVER"
echo "e solo se entra, esci da root."
