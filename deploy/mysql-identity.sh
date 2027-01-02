#!/bin/bash
# Run after initial bootstrap and before starting an existing bundled volume.
# Use the volume's original CA and server key. Only the leaf needs a DNS SAN.
(
    set -eu
    umask 077
    cd /var/lib/mysql
    if openssl verify -CAfile ca.pem -purpose sslserver -verify_hostname mysql server-cert.pem >/dev/null 2>&1; then
        exit 0
    fi
    work=$(mktemp -d .identity.XXXXXX)
    trap 'rm -f "$work/leaf.csr" "$work/extensions" "$work/leaf.pem"; rmdir "$work"' EXIT
    openssl req -new -sha256 -subj '/CN=mysql' -key server-key.pem -out "$work/leaf.csr"
    cat > "$work/extensions" <<'EXT'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
extendedKeyUsage=serverAuth
subjectAltName=DNS:mysql
EXT
    openssl x509 -req -in "$work/leaf.csr" -CA ca.pem -CAkey ca-key.pem \
        -set_serial "0x$(openssl rand -hex 16)" -days 825 -sha256 \
        -extfile "$work/extensions" -out "$work/leaf.pem"
    openssl verify -CAfile ca.pem -purpose sslserver -verify_hostname mysql "$work/leaf.pem"
    mv -f "$work/leaf.pem" server-cert.pem
)
