version_newer() {
  local candidate=$1 current=$2 index a b
  local -a candidate_parts current_parts
  IFS=. read -r -a candidate_parts <<< "$candidate"
  IFS=. read -r -a current_parts <<< "$current"
  for ((index = 0; index < 5; index++)); do
    a=${candidate_parts[index]:-0}
    b=${current_parts[index]:-0}
    if ((10#$a != 10#$b)); then
      ((10#$a > 10#$b))
      return
    fi
  done
  return 1
}

valid_version() {
  [[ $1 =~ ^[0-9]{1,8}(\.[0-9]{1,8}){2,4}$ ]]
}

site_get() {
  curl -q -fsS --globoff --proto '=http,https' --connect-timeout 5 --max-time 10 "$SITE$1"
}

api_get() {
  curl -q -fsS --globoff --proto '=https' --connect-timeout 5 --max-time 10 "$API$1"
}

json_scalar() {
  local matches
  matches=$(printf '%s\n' "$1" | tr '\r\n' ' ' |
    LC_ALL=C grep -oE "\"$2\"[[:space:]]*:[[:space:]]*($3)[[:space:]]*[,}]" |
    sed -E 's/^[^:]*:[[:space:]]*//; s/[[:space:]]*[,}]$//; s/^"//; s/"$//') || return 1
  [[ $matches != *$'\n'* ]] || return 1
  printf '%s\n' "$matches"
}

check_script_version() {
  local response latest
  if response=$(site_get /otc/seller/latest.json 2>/dev/null) &&
    latest=$(json_scalar "$response" version '"[0-9.]+"') && valid_version "$latest"; then
    log "latest script version: $latest"
    if version_newer "$latest" "$SCRIPT_VERSION"; then
      say "这个脚本有新版本 ${latest}。到 $SITE/otc 复制新的一行命令，然后运行它。" \
        "A newer version of this script ($latest) is available. Copy the new one-line command from $SITE/otc and run it."
      exit 0
    fi
  else
    log 'latest script version: unavailable'
    say '暂时查不到有没有新版本。脚本先用这一版继续。' 'Could not check for a newer version. The script will continue with this version.'
  fi
}

qclient_version() {
  local version
  QCLIENT=$(type -P qclient) || return 1
  OUTPUT=$("$QCLIENT" --signature-check=false --version 2>&1) || return 1
  version=${OUTPUT#qclient }
  valid_version "$version" || return 1
  QCLIENT_VERSION=$version
  ! version_newer "$MIN_QCLIENT" "$QCLIENT_VERSION"
}

ensure_qclient() {
  local install_path=$PATH openssl_path installer
  STEP=qclient
  if ! qclient_version; then
    log "qclient missing or older than $MIN_QCLIENT (found ${QCLIENT_VERSION:-none})"
    say "这台电脑上没有 qclient，或者 qclient 的版本低于 ${MIN_QCLIENT}。" \
      "qclient is missing, or its version is older than $MIN_QCLIENT."
    say '脚本可以下载官方安装程序并运行。安装时可能要输入这台电脑的开机密码。' \
      'The script can download and run the official installer. The installer may ask for your computer login password.'
    confirm_go '现在安装 qclient 吗？' 'Install qclient now?' \
      '回车 = 开始安装；n + 回车 = 退出脚本：' 'Enter = start the installation; n + Enter = quit the script: ' || exit 0
    if [ "$OS" = Darwin ]; then
      openssl_path=$(brew --prefix openssl@3 2>/dev/null) &&
        [ -x "$openssl_path/bin/openssl" ] ||
        fail '安装 qclient 需要 openssl@3，这台 Mac 上没有。' 'qclient installation requires openssl@3, which is missing on this Mac.' \
          '在终端运行 brew install openssl@3。装好后，重新运行这个脚本。' 'Run brew install openssl@3 in Terminal, then run this script again.'
      install_path="$openssl_path/bin:$PATH"
    fi
    installer=$(mktemp "${TMPDIR:-/tmp}/quil-otc-installer.XXXXXXXX") ||
      fail '脚本无法在临时文件夹里建安装文件。' 'The script could not create a temporary file for the installer.'
    INSTALLER_FILE=$installer
    curl -q -fsS --proto '=https' --connect-timeout 10 --max-time 60 "$INSTALLER" -o "$installer" ||
      fail '下载官方安装程序失败。' 'Downloading the official installer failed.' \
        '检查网络，然后重新运行脚本。' 'Check your internet connection and run the script again.'
    if ((EUID == 0)); then
      PATH="$install_path" /bin/bash "$installer" ||
        fail '官方安装程序没有装成功。' 'The official installer did not finish.'
    else
      sudo env PATH="$install_path" /bin/bash "$installer" ||
        fail '官方安装程序没有装成功。' 'The official installer did not finish.'
    fi
    rm -f -- "${installer:?}"
    INSTALLER_FILE=''
    log 'qclient installer finished'
    PATH="/usr/local/bin:$PATH"
    hash -r
    qclient_version ||
      fail "装完后还是找不到 qclient $MIN_QCLIENT 或更新的版本。" "qclient $MIN_QCLIENT or newer is still missing after installation." \
        '关掉终端，重新打开，再运行一次脚本。如果还失败，把诊断信息发给我们。' 'Close Terminal and open it again, then run the script again. If it still fails, send us the diagnostics.'
  fi
  log "qclient: $QCLIENT_VERSION at $QCLIENT"
  OUTPUT=
}

set_rpc() {
  local config="$HOME/.quilibrium/qclient-config.yaml"
  STEP=RPC
  if [ -f "$config" ] && [ ! -e "$config.bak-otc" ] && [ ! -L "$config.bak-otc" ]; then
    (set -o noclobber; cat "$config" > "$config.bak-otc") ||
      fail '脚本无法备份 qclient 的设置文件。' 'The script could not back up the qclient settings file.'
  fi
  local start=$SECONDS status=0
  OUTPUT=$("$QCLIENT" --signature-check=false config set-custom-rpc "$RPC" </dev/null 2>&1) || status=$?
  log_qclient 'config set-custom-rpc' "$status" "$((SECONDS - start))"
  ((status == 0)) ||
    fail "脚本无法让 qclient 改连 ${RPC}。" "The script could not configure qclient to connect to $RPC."
}

uint() {
  local value=$1
  while [[ $value == 0?* ]]; do value=${value#0}; done
  [[ $value =~ ^[0-9]{1,19}$ ]] || return 1
  if ((${#value} == 19 && ${value:0:1} == 9 && 10#${value:1} > MAX_UNITS % 1000000000000000000)); then
    return 1
  fi
  NUMBER=$value
}

group_digits() {
  local digits=$1 out=''
  while ((${#digits} > 3)); do
    out=",${digits: -3}$out"
    digits=${digits:0:${#digits}-3}
  done
  printf '%s%s' "$digits" "$out"
}

fmt_quil() {
  local value=$1
  local fraction
  printf -v fraction '%012d' "$((value % UNITS_PER_QUIL * 125))"
  fraction=${fraction%%"${fraction##*[!0]}"}
  printf '%s%s' "$(group_digits "$((value / UNITS_PER_QUIL))")" "${fraction:+.$fraction}"
}

parse_quil() {
  local whole fraction
  [[ $1 =~ ^([0-9]{1,10})(\.([0-9]{1,12}))?$ ]] || return 1
  whole=${BASH_REMATCH[1]}
  fraction=${BASH_REMATCH[3]}000000000000
  fraction=$((10#${fraction:0:12}))
  ((fraction % 125 == 0)) || return 1
  fraction=$((fraction / 125))
  ((10#$whole <= (MAX_UNITS - fraction) / UNITS_PER_QUIL)) || return 1
  NUMBER=$((10#$whole * UNITS_PER_QUIL + fraction))
  ((NUMBER > 0))
}

short_path() {
  local path=$1 home
  for home in "$HOME" "$(cd -- "$HOME" 2>/dev/null && pwd -P)"; do
    case "$path" in
      "$home") printf '~'; return ;;
      "$home"/*) printf '%s/%s' '~' "${path#"$home"/}"; return ;;
    esac
  done
  printf '%s' "$path"
}

