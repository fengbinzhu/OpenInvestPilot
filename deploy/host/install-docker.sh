#!/bin/bash
# Ubuntu 24.04. The unprivileged --check path does not create files or start units.
set +x
set -Eeuo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH DOCKER_CONFIG
base=/pan1/web
key=/etc/apt/keyrings/docker.asc
source_file=/etc/apt/sources.list.d/docker.sources
source_uri=https://download.docker.com/linux/ubuntu
packages=(docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin)
units=(docker.socket docker.service containerd.service)
masked=0
work=
die() { echo "停止。$1" >&2; exit 1; }
trap 'echo "安装在第 $LINENO 行停止，请检查上方错误。" >&2' ERR

daemon_settings() {
    cat <<'JSON'
{
  "data-root": "/pan1/web/docker",
  "bip": "10.245.0.1/24",
  "default-address-pools": [{"base": "10.246.0.0/16", "size": 24}],
  "log-driver": "local",
  "log-opts": {"max-size": "10m", "max-file": "3"}
}
JSON
}

containerd_settings() {
    cat <<'TOML'
version = 4
root = "/pan1/web/containerd"
state = "/run/containerd"
disabled_plugins = ["io.containerd.cri.v1.images", "io.containerd.cri.v1.runtime", "io.containerd.grpc.v1.cri"]
TOML
}

mount_settings() {
    cat <<'UNIT'
[Unit]
RequiresMountsFor=/pan1
AssertPathIsMountPoint=/pan1
UNIT
}

apt_settings() {
    cat <<'APT'
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: amd64
Signed-By: /etc/apt/keyrings/docker.asc
APT
}

installed() {
    [[ $(dpkg-query -W -f='${Status}' "$1" 2>/dev/null) == 'install ok installed' ]]
}

# Never replace unrelated settings or follow an unexpected symlink.
managed() {
    local path=$1 body=$2
    [[ ! -L $path ]] || die "拒绝链接文件 $path"
    if [[ -e $path ]]; then
        if [[ ! -f $path ]] || ! "$body" | cmp -s - "$path"; then
            die "已有配置与计划不符，保留 $path"
        fi
    fi
}

check_mount() {
    mountpoint -q /pan1 || die '数据盘当前未挂载，拒绝创建目录。'
    device=$(findmnt -nro SOURCE -M /pan1)
    fs=$(findmnt -nro FSTYPE -M /pan1)
    uuid=$(findmnt -nro UUID -M /pan1)
    [[ -b $device && $uuid =~ ^[a-fA-F0-9-]+$ && $fs =~ ^(ext4|xfs)$ ]] ||
        die '无法确定数据盘设备、UUID 或文件系统。'
    [[ $(readlink -e "/dev/disk/by-uuid/$uuid") == "$(readlink -e "$device")" ]] ||
        die '挂载设备与 UUID 不匹配。'
    [[ -f /etc/fstab && ! -L /etc/fstab ]] || die 'fstab 不是普通文件。'
    local rows entry type options native auto source
    rows=$(findmnt --fstab -rn -o TARGET,SOURCE,FSTYPE,OPTIONS)
    entry=$(awk '$1=="/pan1" {print $2, $3, $4}' <<<"$rows")
    if [[ -n $entry ]]; then
        [[ $entry != *$'\n'* ]] || die 'fstab 有多个 /pan1 条目。'
        read -r source type options <<<"$entry"
        [[ $type == "$fs" && ,$options, != *,noauto,* ]] || die 'fstab 文件系统或自动挂载选项不符。'
        [[ $source == "UUID=$uuid" || $source == "$device" || $source == "/dev/disk/by-uuid/$uuid" ]] ||
            die 'fstab 已配置另一个设备。'
        boot=fstab
        return
    fi
    native=$(systemctl show -p FragmentPath --value pan1.mount)
    auto=$(systemctl show -p FragmentPath --value pan1.automount)
    source=$(systemctl show -p SourcePath --value pan1.mount)
    if [[ -n $native || -n $auto || ( -n $source && $source != /proc/self/mountinfo ) ]]; then
        if systemctl is-enabled --quiet pan1.mount || systemctl is-enabled --quiet pan1.automount; then
            boot=systemd
            return
        fi
        die '检测到其他挂载单元，无法确认已启用，未改 fstab。'
    fi
    local path
    for path in /etc/rc.local /etc/systemd/system /usr/local/lib/systemd/system \
        /etc/init.d /etc/cron.d /etc/crontab /var/spool/cron/crontabs /etc/cloud/cloud.cfg.d \
        /var/lib/cloud/scripts/per-boot /etc/auto.master /etc/auto.master.d; do
        [[ -r $path ]] || continue
        if grep -rsIEq "(mount[[:blank:]].*(/pan1([[:space:]]|$)|$uuid)|^Where=/pan1/?$|^[[:space:]-]*\\[?.*$uuid.*[[:space:]]/pan1|^/pan1[[:space:]])" "$path"; then
            die '检测到其他可能的开机挂载脚本，未改 fstab。'
        fi
    done
    boot=add
}

check_routes() {
    python3 -IB - "$1" <<'PY'
import ipaddress, json, re, subprocess, sys
plans = tuple(map(ipaddress.ip_network, ("10.245.0.0/24", "10.246.0.0/16")))
managed = sys.argv[1] == "1"
routes = json.loads(subprocess.check_output(["ip", "-4", "-j", "route", "show", "table", "all"]))
for route in routes:
    dst, dev = route.get("dst", "default"), route.get("dev", "")
    if dst in {"default", "0.0.0.0/0"}:
        continue
    net = ipaddress.ip_network(dst, strict=False)
    if managed and ((dev == "docker0" and net.subnet_of(plans[0])) or
                    (re.fullmatch("br-[0-9a-f]{12}", dev) and net.subnet_of(plans[1]))):
        continue
    if any(p.overlaps(net) for p in plans):
        sys.exit("路由与拟用的 Docker 网段冲突，未继续安装。")
PY
}

preflight() {
    [[ $# -eq 0 || ( $# -eq 1 && $1 == --check ) ]] || die '可选参数仅有 --check。'
    [[ $EUID -eq 0 || ${1:-} == --check ]] || die '请由管理员运行安装，或使用 --check 只读预检。'
    if [[ $(dpkg --print-architecture) != amd64 ]] || ! grep -qx 'VERSION_CODENAME=noble' /etc/os-release; then
        die '需要 Ubuntu 24.04 amd64。'
    fi
    for tool in findmnt curl gpg ip openssl apt-get flock systemctl python3 mountpoint; do
        command -v "$tool" >/dev/null || die "缺少 $tool"
    done
    [[ -d /run/systemd/system && -x $base/tools/install-cert.sh ]] || die '需要 systemd 和证书工具。'
    [[ $(realpath -e "$base") == "$base" && $(stat -c %u:%a "$base") == "$(id -u web):700" ]] ||
        die '工作目录所有者、权限或路径异常。'
    check_mount
    local path pkg unit known=0
    for path in "$base"/{docker,containerd,stacks,certs,cert-inbox,keys} \
        "$base"/stacks/{oip,oip-check} /etc/{docker,containerd,apt/keyrings} \
        /etc/systemd/system/{docker,containerd}.service.d; do
        [[ ! -L $path && ( ! -e $path || -d $path ) ]] || die "目录异常 $path"
    done
    for path in "$base/docker" "$base/containerd"; do
        if [[ -e $path && $(stat -c %u "$path") != 0 ]]; then
            die "存储目录所有者异常 $path"
        fi
    done
    managed /etc/docker/daemon.json daemon_settings
    managed /etc/containerd/config.toml containerd_settings
    managed "$source_file" apt_settings
    [[ ! -L $key && ! -e /etc/apt/sources.list.d/docker.list ]] || die '软件源路径冲突。'
    for unit in docker containerd; do
        managed "/etc/systemd/system/$unit.service.d/oip-mount.conf" mount_settings
    done
    for pkg in docker.io docker-compose docker-compose-v2 docker-doc podman-docker containerd runc; do
        if installed "$pkg"; then die "存在冲突包 $pkg，不自动删除。"; fi
    done
    missing=()
    for pkg in "${packages[@]}"; do
        if ! installed "$pkg"; then missing+=("$pkg"); fi
    done
    if [[ -f /etc/docker/daemon.json && -f /etc/containerd/config.toml ]]; then known=1; fi
    if (( !known )) && { command -v dockerd >/dev/null || command -v containerd >/dev/null; }; then
        die '发现非本脚本管理的 Docker 或 containerd。'
    fi
    if (( ${#missing[@]} )); then
        for unit in "${units[@]}"; do
            if systemctl is-active -q "$unit"; then die '存在活动服务，拒绝在运行中安装缺失组件。'; fi
            [[ ! -L /etc/systemd/system/$unit && ! -L /run/systemd/system/$unit ]] ||
                die "已有屏蔽或替代单元 $unit"
        done
    fi
    check_routes "$known"
    printf '只读检查通过。当前挂载为 /pan1，文件系统为 %s。\n' "$fs"
    case $boot in
        add) echo '未发现持久挂载。将备份并追加 UUID、nofail 至 fstab，校验失败恢复原件。' ;;
        *) echo "已检测到 $boot 持久挂载，保留原配置。" ;;
    esac
    echo '拟用 10.245.0.1/24 网桥和 10.246.0.0/16 地址池（按 /24 分配），与当前路由不冲突。'
    echo '仅在数据盘挂载后启动 Docker 和 containerd，数据存储于 /pan1/web/{docker,containerd}。'
    echo '配置 Docker 官方签名源及本地日志轮转（10 MiB × 3）。需要安装的包如下。'
    if (( ${#missing[@]} )); then printf '  %s\n' "${missing[@]}"; else echo '  无'; fi
    echo '创建两个隔离项目目录、受限的证书与备份目录，首次生成自签名证书。'
    echo '将 web 加入 docker 组（等同主机管理员级权限）。不改 SSH 或现有防火墙配置，不重启主机。'
    echo 'Docker 启动后会自动维护自己的容器网络和 NAT 规则。'
}

ensure_mount() {
    local backup next pass
    if [[ $boot == add ]]; then
        backup=$(mktemp /etc/fstab.oip.XXXXXXXX)
        cp -p /etc/fstab "$backup"
        next=$(mktemp /etc/.fstab-oip.XXXXXXXX)
        cp -p "$backup" "$next"
        pass=2
        if [[ $fs == xfs ]]; then pass=0; fi
        printf '\n# OpenInvestPilot data volume\nUUID=%s /pan1 %s defaults,nofail 0 %s\n' "$uuid" "$fs" "$pass" >>"$next"
        if ! findmnt --verify --tab-file "$next"; then
            rm -f "$next"
            die '候选设置校验失败，原 fstab 未变化。'
        fi
        cmp -s "$backup" /etc/fstab || die 'fstab 已被其他操作修改，已停止。'
        mv -Tf "$next" /etc/fstab
        if ! findmnt --verify --tab-file /etc/fstab; then
            cp -p "$backup" /etc/fstab
            die '挂载表校验失败，已还原。'
        fi
        echo "已通过挂载校验，原件保存在 $backup"
    elif [[ $boot == fstab ]]; then
        findmnt --verify --tab-file /etc/fstab
    fi
}

write_new() {
    local path=$1 generator=$2 mode=$3
    if [[ ! -e $path ]]; then
        "$generator" >"$work/new"
        install -m "$mode" "$work/new" "$path"
    fi
    managed "$path" "$generator"
}

ensure_config() {
    local unit
    for unit in docker containerd; do
        if [[ ! -d /etc/systemd/system/$unit.service.d ]]; then
            install -d -m 0755 "/etc/systemd/system/$unit.service.d"
        fi
        write_new "/etc/systemd/system/$unit.service.d/oip-mount.conf" mount_settings 0644
    done
    for unit in docker containerd; do
        if [[ ! -d /etc/$unit ]]; then install -d -m 0755 "/etc/$unit"; fi
    done
    write_new /etc/docker/daemon.json daemon_settings 0644
    write_new /etc/containerd/config.toml containerd_settings 0644
    for unit in docker containerd; do
        if [[ ! -d $base/$unit ]]; then install -d -m 0710 "$base/$unit"; fi
        [[ $(stat -c %u "$base/$unit") == 0 ]] || die "存储目录所有者异常 $unit"
    done
    systemctl daemon-reload
}

verify_key() {
    local fingerprint
    fingerprint=$(gpg --homedir "$work" --batch --no-options --show-keys --with-colons "$1" 2>/dev/null |
        awk -F: '$1=="pub" {primary=1} $1=="fpr" && primary {print $10; primary=0}')
    [[ $fingerprint == 9DC858229FC7DD38854AE2D88D81803C0EBFCD88 ]] ||
        die 'Docker 官方仓库签名主键指纹不符。'
}

install_engine() {
    if [[ -e $key ]]; then
        verify_key "$key"
    else
        curl -qfsS --proto '=https' --max-time 45 --retry 2 "$source_uri/gpg" -o "$work/docker.asc"
        verify_key "$work/docker.asc"
        if [[ ! -d /etc/apt/keyrings ]]; then install -d -m 0755 /etc/apt/keyrings; fi
        install -m 0644 "$work/docker.asc" "$key"
    fi
    write_new "$source_file" apt_settings 0644
    if (( ! ${#missing[@]} )); then return; fi

    export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 NEEDRESTART_MODE=l
    apt-get -o Dir::Etc::sourcelist="$source_file" -o Dir::Etc::sourceparts=- \
        -o APT::Get::List-Cleanup=0 -o APT::Update::Error-Mode=any update
    local pkg version
    local -a exact=() opts=(--no-remove --no-upgrade --no-install-recommends -o Dpkg::Options::=--force-confold)
    for pkg in "${missing[@]}"; do
        version=$(apt-cache madison "$pkg" | awk -v uri="$source_uri" \
            '$4=="|" && $5==uri && $6=="noble/stable" && !found {print $3; found=1}')
        [[ -n $version ]] || die "找不到官方签名源中的 $pkg"
        exact+=("$pkg=$version")
    done
    apt-get -s "${opts[@]}" install "${exact[@]}" >"$work/apt-plan"
    if grep -Eq '^(Remv |Inst [^ ]+ \[)' "$work/apt-plan"; then
        die '需要卸载或升级现有包，未安装。'
    fi
    # Prevent both postinst and socket activation before validating the package config.
    masked=1
    systemctl mask --runtime "${units[@]}"
    for unit in "${units[@]}"; do
        [[ $(readlink "/run/systemd/system/$unit") == /dev/null ]] || die "无法临时屏蔽 $unit"
    done
    apt-get -y "${opts[@]}" install "${exact[@]}"
}

prepare_dir() {
    local path=$1 owner=$2 group=$3 mode=$4
    [[ ! -L $path && ( ! -e $path || -d $path ) ]] || die "拒绝链接或非目录 $path"
    install -d -o "$owner" -g "$group" -m "$mode" "$path"
}

prepare_data() {
    local project dir
    prepare_dir "$base/stacks" web web 0700
    for project in oip oip-check; do
        prepare_dir "$base/stacks/$project" web web 0700
        for dir in strategies logs workerlogs cache charts inbox outbox backups; do
            prepare_dir "$base/stacks/$project/$dir" 10001 10001 0700
        done
    done
    prepare_dir "$base/stacks/oip-check/database" 999 999 0700
    prepare_dir "$base/stacks/oip-check/fixtures" web web 0755
    prepare_dir "$base/keys" web web 0700
    prepare_dir "$base/cert-inbox" web web 0700
    prepare_dir "$base/certs" 0 101 0750
    "$base/tools/install-cert.sh" --bootstrap
}

unmask_ours() {
    if (( masked )); then
        systemctl unmask --runtime "${units[@]}"
        masked=0
    fi
}

start_engine() {
    managed /etc/docker/daemon.json daemon_settings
    managed /etc/containerd/config.toml containerd_settings
    dockerd --validate --config-file=/etc/docker/daemon.json
    containerd --config /etc/containerd/config.toml config dump |
        python3 -IB -c 'import sys, tomllib; sys.exit(tomllib.loads(sys.stdin.read())["root"] != "/pan1/web/containerd")'
    mountpoint -q /pan1 || die '启动前数据盘已掉线。'
    unmask_ours
    systemctl daemon-reload
    for unit in docker containerd; do
        systemctl show "$unit.service" -p RequiresMountsFor --value | tr ' ' '\n' |
            grep -Fx /pan1 >/dev/null || die '挂载依赖未生效。'
    done
    systemctl enable --now containerd.service docker.socket docker.service
    systemctl is-active --quiet containerd.service
    systemctl is-active --quiet docker.service
    [[ $(docker info --format '{{.DockerRootDir}}:{{.LoggingDriver}}') == "$base/docker:local" ]] ||
        die 'Docker 存储位置或日志驱动不符。'
    [[ $(docker network inspect bridge --format '{{(index .IPAM.Config 0).Subnet}}') == 10.245.0.0/24 ]] ||
        die 'Docker 网桥与规划不符。'
    check_routes 1
    getent group docker >/dev/null || die '未创建 docker 组。'
    if ! id -nG web | tr ' ' '\n' | grep -Fx docker >/dev/null; then
        usermod -aG docker web
    fi
    id -nG web | tr ' ' '\n' | grep -Fx docker >/dev/null
    echo '安装检查通过，挂载依赖、网桥、日志、服务状态和 docker 组已核实。'
    docker --version
    containerd --version
    docker buildx version
    docker compose version
    findmnt -n -o TARGET,FSTYPE -M /pan1
    df -h / "$base/docker" "$base/containerd"
    echo '应用未启动。当前登录会话可能需要重新登录才能使用 docker 组。'
}

cleanup() {
    local status=$?
    trap - EXIT INT TERM HUP
    unmask_ours
    if [[ -n $work ]]; then rm -rf -- "$work"; fi
    exit "$status"
}

main() {
    exec 8<"$base"
    flock -n 8 || die '已有安装任务。'
    preflight "$@"
    if [[ ${1:-} == --check ]]; then return; fi
    work=$(mktemp -d "$base/.oip-install.XXXXXXXX")
    trap cleanup EXIT
    trap 'exit 1' INT TERM HUP
    export DOCKER_CONFIG="$work/cli"
    ensure_mount
    ensure_config
    install_engine
    prepare_data
    start_engine
}
main "$@"
