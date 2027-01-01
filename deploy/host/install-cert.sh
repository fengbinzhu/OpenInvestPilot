#!/bin/bash
# Bootstrap once, then rotate the pair with one atomic switch inside the bind mount.
set +x
set -Eeuo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH DOCKER_CONFIG
base=/pan1/web
certs=$base/certs
inbox=$base/cert-inbox
names=(openinvestpilot.ai www.openinvestpilot.ai)
die() { echo "$1" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die '请由管理员运行证书安装脚本。'
[[ $# -eq 0 || ( $# -eq 1 && $1 == --bootstrap ) ]] || die '参数错误。'
mountpoint -q /pan1 || die '数据盘尚未挂载。'
[[ $(realpath -e "$certs") == "$certs" && $(stat -c %u:%g:%a "$certs") == 0:101:750 ]] ||
    die '证书目录权限不符合预期。'
exec 9<"$certs"
flock -n 9 || die '已有证书安装任务。'

validate_pair() {
    local pair=$1 hostname
    [[ -f $pair/fullchain.pem && -f $pair/privkey.pem ]] || die '证书对不完整。'
    if grep -q 'PRIVATE KEY' "$pair/fullchain.pem"; then die '证书链中混入私钥。'; fi
    openssl x509 -in "$pair/fullchain.pem" -checkend 0 -noout >/dev/null 2>&1 ||
        die '证书无效或已过期。'
    for hostname in "${names[@]}"; do
        openssl verify -no-CApath -no-CAstore -CAfile "$trust" -purpose sslserver \
            -verify_hostname "$hostname" "$pair/fullchain.pem" >/dev/null 2>&1 ||
            die '证书域名、有效期或签发链校验失败。'
    done
    openssl x509 -in "$pair/fullchain.pem" -pubkey -noout >"$work/leaf.pub" 2>/dev/null
    openssl pkey -in "$pair/privkey.pem" -passin stdin <<<'' -check -noout >/dev/null 2>&1 ||
        die '需要有效的未加密 PEM 私钥。'
    openssl pkey -in "$pair/privkey.pem" -passin stdin <<<'' -pubout >"$work/key.pub" 2>/dev/null
    cmp -s "$work/leaf.pub" "$work/key.pub" || die '证书与私钥不匹配。'
}

select_pair() {
    ln -sfn "$1" "$work/link" || return 1
    mv -Tf "$work/link" "$certs/current"
}

reload_nginx() {
    docker exec "$container" nginx -t >/dev/null 2>&1 &&
        docker exec "$container" nginx -s reload >/dev/null 2>&1
}

served() {
    # Pin the exact leaf on the local socket, including on the self-signed first boot.
    python3 -IB - "$1" <<'PY'
from pathlib import Path
import socket, ssl, sys, time
leaf = Path(sys.argv[1]).read_text().split("-----END CERTIFICATE-----", 1)[0]
expected = ssl.PEM_cert_to_DER_cert(leaf.strip() + "\n-----END CERTIFICATE-----\n")
ctx = ssl.create_default_context(cafile=sys.argv[1])
ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
for _ in range(24):
    try:
        for host in ("openinvestpilot.ai", "www.openinvestpilot.ai"):
            with socket.create_connection(("127.0.0.1", 443), timeout=1) as sock:
                with ctx.wrap_socket(sock, server_hostname=host) as tls:
                    if tls.getpeercert(binary_form=True) != expected:
                        break
        else:
            sys.exit(0)
    except OSError:
        pass
    time.sleep(0.25)
sys.exit(1)
PY
}

work=$(mktemp -d "$certs/.stage.XXXXXXXX")
export DOCKER_CONFIG="$work/cli"
candidate=pair-${work##*.}
old=
rollback=0
cleanup() {
    local status=$?
    trap - EXIT HUP INT TERM
    if ((rollback)); then
        echo '新证书未生效，正在恢复旧证书。' >&2
        if ! select_pair "$old" || ! reload_nginx || ! served "$certs/$old/fullchain.pem"; then
            echo '旧证书已保留，请立即检查 nginx 和 current 指向。' >&2
        else
            chmod 0700 "$certs/$candidate"
        fi
        status=1
    fi
    rm -rf -- "$work"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

if [[ -L $certs/current ]]; then
    old=$(readlink "$certs/current")
    [[ $old =~ ^pair-[A-Za-z0-9]+$ && -d $certs/$old && ! -L $certs/$old ]] ||
        die '现有证书路径异常。'
    [[ -f $certs/$old/fullchain.pem && ! -L $certs/$old/fullchain.pem &&
        -f $certs/$old/privkey.pem && ! -L $certs/$old/privkey.pem ]] || die '现有证书文件异常。'
    [[ $(stat -c %u:%g:%a "$certs/$old/privkey.pem") == 101:101:400 ]] ||
        die '现有私钥权限异常。'
elif [[ -e $certs/current ]]; then
    die '现有证书目录不符合安装布局。'
fi
for item in fullchain.pem privkey.pem; do
    if [[ -e $certs/$item || -L $certs/$item ]]; then
        [[ $(readlink "$certs/$item") == "current/$item" ]] || die '拒绝覆盖非本脚本管理的证书。'
    elif [[ ${1:-} == --bootstrap ]]; then
        ln -s "current/$item" "$certs/$item"
    else
        die '请先运行主安装脚本。'
    fi
done
if [[ ${1:-} == --bootstrap && -n $old ]]; then
    echo '保留现有证书。'
    exit 0
fi

mkdir "$work/new"
if [[ ${1:-} == --bootstrap ]]; then
    openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 365 \
        -subj "/CN=${names[0]}" -addext "subjectAltName=DNS:${names[0]},DNS:${names[1]}" \
        -addext "basicConstraints=critical,CA:FALSE" -addext "extendedKeyUsage=serverAuth" \
        -keyout "$work/new/privkey.pem" -out "$work/new/fullchain.pem" >/dev/null 2>&1
    trust=$work/new/fullchain.pem
else
    [[ -n $old && $(realpath -e "$inbox") == "$inbox" ]] || die '缺少证书收件目录或旧证书。'
    for item in fullchain.pem privkey.pem; do
        src=$inbox/$item
        [[ -f $src && ! -L $src && $(stat -c %h "$src") == 1 ]] || die '需要两份独立的 PEM 文件。'
        if [[ $item == privkey.pem ]]; then
            [[ $(stat -c %a "$src") =~ ^[46]00$ ]] || die '请将输入私钥权限设为 600 或 400。'
        fi
        install -m 0600 "$src" "$work/new/$item"
    done
    trust=$work/ca.pem
    for alg in rsa ecc; do
        curl -qfsS --proto '=https' --max-time 30 \
            "https://developers.cloudflare.com/ssl/static/origin_ca_${alg}_root.pem" \
            -o "$work/$alg.pem"
        openssl x509 -in "$work/$alg.pem" -outform PEM >>"$trust"
    done
    container=$(docker ps -q --no-trunc --filter label=com.docker.compose.project=oip \
        --filter label=com.docker.compose.service=nginx)
    [[ $container =~ ^[a-f0-9]{64}$ ]] || die '未找到唯一运行中的正式 nginx。'
    mount=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/certs"}}{{.Source}}:{{.RW}}{{end}}{{end}}' "$container")
    [[ $mount == "$certs:false" ]] || die '正式 nginx 证书只读挂载不符。'
fi
validate_pair "$work/new"
chown 0:101 "$work/new" "$work/new/fullchain.pem"
chmod 0750 "$work/new"
chmod 0440 "$work/new/fullchain.pem"
chown 101:101 "$work/new/privkey.pem"
chmod 0400 "$work/new/privkey.pem"
mv -T "$work/new" "$certs/$candidate"
if [[ -n $old ]]; then
    rollback=1
fi
select_pair "$candidate"
if [[ -n $old ]]; then
    if ! reload_nginx || ! served "$certs/$candidate/fullchain.pem"; then
        die 'nginx 校验、重载或证书回读失败。'
    fi
    rollback=0
    chmod 0700 "$certs/$old"
    echo '已重载正式 nginx，两个域名回读证书均一致。'
else
    echo '已生成双域名自签名证书，仅供 Cloudflare Full 初始连接。'
fi
