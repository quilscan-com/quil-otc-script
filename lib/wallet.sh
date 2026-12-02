wallet_name() {
  local name=${1##*/}
  printf '%s' "$name"
  if [[ $name =~ ^otc-restore(-[0-9]+)?$ ]]; then
    tr_text '（之前用 Private Key 恢复的）' ' (restored from your private key)'
  fi
}

wallet_cfg() {
  local folder=$1
  [ -r "$folder/config.yml" ] && [ -f "$folder/config.yml" ]
}

wallet_access_hint() {
  local folder=$1
  [ -d "$folder" ] && {
    [ ! -x "$folder" ] ||
      { [ -f "$folder/config.yml" ] && [ ! -r "$folder/config.yml" ]; } ||
      { [ -f "$folder/keys.yml" ] && [ ! -r "$folder/keys.yml" ]; }
  } || return 1
  say "当前账户无法读取钱包：$(short_path "$folder")。" \
    "The current account cannot read this wallet: $(short_path "$folder")."
  say '如果钱包属于系统账户，请联系管理员，让管理员在钱包所属账户下处理。' \
    'If this wallet belongs to a system account, ask an administrator to handle it as the wallet owner.'
}

find_wallets() {
  local folder path seen
  local -a system_folders
  case "$OS" in
    Darwin) system_folders=('/Library/Application Support/quilibrium/.config') ;;
    Linux) system_folders=("$HOME/ceremonyclient/node/.config" '/root/ceremonyclient/node/.config') ;;
  esac
  WALLETS=()
  for folder in "$BASE"/* "$PWD/.config" "$HOME/.config" "$HOME/.quilibrium" "${system_folders[@]}"; do
    wallet_access_hint "$folder" && continue
    wallet_cfg "$folder" || continue
    path=$(cd -- "$folder" && pwd -P) || continue
    for seen in "${WALLETS[@]}"; do
      [ "$seen" != "$path" ] || continue 2
    done
    WALLETS+=("$path")
  done
}

enter_wallet_path() {
  local path
  say 'qclient 的钱包是一个文件夹，里面有 config.yml（钱包设置文件）。' \
    'A qclient wallet is a folder that contains config.yml (the wallet settings file).'
  tr_text '把钱包文件夹拖进这个窗口，或粘贴钱包文件夹的位置，然后按回车：' \
    'Drag the wallet folder into this window or paste its location, then press Enter: '
  IFS= read -e -r path || exit 0
  path=${path%"${path##*[! ]}"}
  [[ $path != \'*\' ]] || path=${path:1:${#path}-2}
  path=${path//\\ / }
  case "$path" in
    '~') path=$HOME ;;
    \~/*) path="$HOME/${path:2}" ;;
    /*) ;;
    *) path="$PWD/$path" ;;
  esac
  wallet_access_hint "$path" && return 1
  if wallet_cfg "$path" && WALLET=$(cd -- "$path" && pwd -P); then return; fi
  log 'manual wallet location: no config.yml there'
  say '这个位置不是钱包文件夹，因为里面没有 config.yml。检查位置，或选别的选项。' \
    'That is not a wallet folder: there is no config.yml inside. Check the location or pick another option.'
  return 1
}

choose_wallet() {
  local i count
  STEP=wallet
  find_wallets
  count=${#WALLETS[@]}
  if ((count == 1)); then
    say "在这台电脑上找到一个钱包：$(wallet_name "${WALLETS[0]}")，位置 $(short_path "${WALLETS[0]}")。" \
      "Found one wallet on this computer: $(wallet_name "${WALLETS[0]}"), at $(short_path "${WALLETS[0]}")."
    if confirm_go '用这个钱包卖币吗？' 'Sell from this wallet?' \
      '回车 = 用这个钱包；n + 回车 = 看别的选项：' 'Enter = use this wallet; n + Enter = see other options: '; then
      WALLET=${WALLETS[0]}
      return
    fi
  elif ((count == 0)); then
    say '脚本在这台电脑上没找到钱包。qclient 的钱包是一个钱包文件夹，里面存着钥匙。' \
      'No wallet was found on this computer. A qclient wallet stores its keys in a folder.'
  else
    say "在这台电脑上找到 $count 个钱包。每个钱包文件夹里存着一个钱包的钥匙。" \
      "Found $count wallets on this computer. Each wallet folder holds the keys of one wallet."
  fi
  say 'legacy wallet 是你以前用的老钱包。下面说的 Private Key，是 legacy wallet 导出的私钥（也叫 peerPrivKey）。' \
    'Your legacy wallet is the wallet you used before. "Private key" below means the private key (peerPrivKey) that you exported from your legacy wallet.'
  while :; do
    MENU=()
    for ((i = 0; i < count; i++)); do
      MENU+=("$(wallet_name "${WALLETS[i]}")"$'\n'"$(short_path "${WALLETS[i]}")")
    done
    MENU+=("$(tr_text '我只有 legacy wallet 的 Private Key' "I only have my legacy wallet's private key")"$'\n'"$(tr_text '用它在这台电脑上建一个钱包' 'Create a wallet on this computer from it')")
    MENU+=("$(tr_text '我的钱包在别的文件夹' 'My wallet is in another folder')"$'\n'"$(tr_text '我来输入钱包文件夹的位置' 'Enter the wallet folder location')")
    MENU+=("$(tr_text '退出脚本' 'Quit the script')")
    if ((count == 0)); then
      menu '怎么找到你的钱包？' 'How should the script find your wallet?'
    else
      menu '用哪个钱包卖币？' 'Which wallet do you want to sell from?'
    fi
    if ((CHOICE < count)); then
      WALLET=${WALLETS[CHOICE]}
      return
    fi
    case $((CHOICE - count)) in
      0) restore_wallet; return ;;
      1) enter_wallet_path && return ;;
      *) exit 0 ;;
    esac
  done
}

wallet_key() {
  LC_ALL=C awk '$1 == "peerPrivKey:" {
    key=$2; gsub(/["\047]/,"",key); sub(/^0x/,"",key)
    if (length(key) == 228 && key ~ /^[[:xdigit:]]+$/) print tolower(key)
  }' "$1/config.yml"
}

restore_wallet() {
  local key='' line path name=otc-restore i=1 temp
  local key_pattern='(^|[^[:xdigit:]])(0[xX])?([[:xdigit:]]{228})([^[:xdigit:]]|$)'
  STEP=private-key
  say 'Private Key 是一串 228 位的字母和数字，由 0 到 9 和 a 到 f 组成，也叫 peerPrivKey。脚本只在这台电脑上用它建钱包，不会上传。' \
    'Your private key (peerPrivKey) is a 228-character string of 0–9 and a–f. The script uses it only on this computer to create the wallet and never uploads it.'
  while [ -z "$key" ]; do
    IFS= read -r -s -p "$(tr_text '粘贴 Private Key，然后按回车（粘贴时屏幕上不显示字符，这是正常的）：' \
      'Paste your private key and press Enter (nothing shows while you paste; this is normal): ')" line || exit 0
    printf '\n'
    if [[ $line =~ $key_pattern ]]; then
      key=${BASH_REMATCH[3]}
      key=$(printf '%s' "$key" | tr 'A-F' 'a-f')
      log 'private key: accepted (not logged)'
    else
      log 'private key: input not recognised (not logged)'
      say '这不像完整的 Private Key。完整的 Private Key 有 228 位，由 0 到 9 和 a 到 f 组成。重新复制完整的一串，再粘贴。' \
        'That does not look like a full private key. A full private key has 228 characters of 0–9 and a–f. Copy the whole string again and paste it.'
    fi
  done
  unset line
  [[ $line =~ ^$ ]]
  for path in "${WALLETS[@]}"; do
    if [ "$(wallet_key "$path")" = "$key" ]; then
      WALLET=$path
      log "private key matches existing wallet ${path##*/}"
      say "这台电脑上已经有用这把 Private Key 建的钱包 $(wallet_name "$path")。脚本直接用这个钱包。" \
        "This computer already has a wallet for this private key: $(wallet_name "$path"). The script will use this wallet."
      return
    fi
  done

  say '正在查这把 Private Key 下的 legacy 币，可能要 1 到 2 分钟…' \
    'Looking up the legacy coins for this private key. This can take 1–2 minutes…'
  scan_legacy --ed448-pub "${key:114}"
  if ((${#LEGACY_ADDR[@]} == 0)); then
    log 'private key has no legacy coins'
    say '这把 Private Key 下没有可以 shield 的 legacy 币。' 'There are no legacy coins left to shield for this key.'
    say '如果币已经 shield 过，重新运行脚本，选「我的钱包在别的文件夹」，再输入当初 shield 时用的钱包文件夹。这个钱包文件夹里有 config.yml 和 keys.yml。' \
      'If the coins were already shielded, run the script again and choose "My wallet is in another folder". Then enter the wallet folder that you shielded from. That folder has config.yml and keys.yml.'
    exit 0
  fi
  while [ -e "$BASE/$name" ] || [ -L "$BASE/$name" ]; do
    i=$((i + 1))
    name="otc-restore-$i"
  done
  WALLET="$BASE/$name"
  STEP=wallet-create
  say "正在这台电脑上建钱包 ${name}…" "Creating wallet $name on this computer…"
  local start=$SECONDS status=0
  OUTPUT=$("$QCLIENT" --signature-check=false node config create "$name" </dev/null 2>&1) || status=$?
  log_qclient "node config create $name" "$status" "$((SECONDS - start))"
  ((status == 0)) || fail '建钱包失败。' 'Creating the wallet failed.'
  temp=$(mktemp "$WALLET/.config-otc.XXXXXXXX") ||
    fail '脚本无法在新的钱包文件夹里写文件。' 'The script could not write to the new wallet folder.'
  if ! printf '%s\n' "$key" | LC_ALL=C awk '
    NR == FNR { key=$0; next }
    $1 == "peerPrivKey:" { sub(/peerPrivKey:.*/, "peerPrivKey: " key); seen++ }
    { print }
    END { if (seen != 1) exit 1 }
  ' - "$WALLET/config.yml" > "$temp" || ! mv -f -- "$temp" "$WALLET/config.yml"; then
    rm -f -- "${temp:?}"
    OUTPUT=
    fail '脚本无法安全地把 Private Key 写进新钱包。' 'The script could not safely write the private key into the new wallet.'
  fi
  unset key
  if [ ! -s "$WALLET/keys.yml" ] || LC_ALL=C grep -Eq '^null:[[:space:]]*$' "$WALLET/keys.yml"; then
    start=$SECONDS status=0
    OUTPUT=$("$QCLIENT" --signature-check=false key create otc-placeholder ed448 --network "$name" </dev/null 2>&1) || status=$?
    log_qclient 'key create' "$status" "$((SECONDS - start))"
    ((status == 0)) || fail '脚本无法给新钱包生成钥匙文件。' 'The script could not create the key file for the new wallet.'
  fi
  NEW_WALLET=1
}

wallet_token() {
  local action=$1
  shift
  local -a command=("$QCLIENT" --signature-check=false token "$action" "$@" --public-rpc --config "$WALLET")
  if [ "$action" = transfer ]; then
    transfer_track_child || return 1
    : > "$WAIT_FILE.not-started" || return 1
    BASH_ENV='' RUST_LOG=off exec /bin/bash -c '
      marker=$1
      shift
      shopt -s execfail
      exec "$@"
      status=$?
      printf "%s\n" exec > "$marker"
      exit "$status"
    ' qclient-transfer "$WAIT_FILE.not-started" "${command[@]}" </dev/null
  fi
  RUST_LOG=off "${command[@]}" </dev/null
}

scan_legacy() {
  scan_legacy_list "$@"
  lock_coins
}

scan_legacy_list() {
  local listing count addr units expected total=0 unknown
  local -a mismatch=('legacy 币清单和总数对不上。' 'The legacy coin list does not match its total.')
  STEP=legacy
  scan_wait "$QCLIENT" --signature-check=false token legacy --public-rpc "$@" ||
    fail '查 legacy 币失败。' 'Looking up legacy coins failed.'
  listing=$(printf '%s\n' "$OUTPUT" | LC_ALL=C awk '
    /^0x[[:xdigit:]]+ [0-9]+(\.[0-9]+)? QUIL \([0-9]+ base units, / &&
      length($1) == 66 && !/, shielded\)$/ && !seen[tolower($1)]++ {
      sub(/^\(/,"",$4); print $4, tolower($1)
    }
  ' | LC_ALL=C sort -nk1,1 -k2,2) || fail "${mismatch[@]}"
  LEGACY_ADDR=()
  LEGACY_UNITS=()
  while read -r units addr; do
    [ -n "$addr" ] || continue
    if ! uint "$units" || ((NUMBER == 0 || NUMBER > MAX_UNITS - total)); then
      fail "${mismatch[@]}"
    fi
    total=$((total + NUMBER))
    LEGACY_ADDR+=("$addr")
    LEGACY_UNITS+=("$NUMBER")
  done <<< "$listing"
  count=${#LEGACY_ADDR[@]}
  if [[ $OUTPUT =~ ([0-9]+)\ base\ units\)\ across\ ([0-9]+)\ unshielded\ legacy\ coins ]]; then
    expected=${BASH_REMATCH[1]}
    unknown=${BASH_REMATCH[2]}
    if [[ $expected == "$total" && $unknown == "$count" ]]; then return; fi
  elif ((count == 0)) && [[ $OUTPUT == *'Legacy coins: none'* ]]; then
    return
  fi
  fail "${mismatch[@]}"
}

query_balance() {
  local status=0 reward_error='Error: balance incomplete: claimable rewards unavailable: not found: no key with id "q-prover-key"'
  local none='(^|[[:space:]])Confidential QUIL coins: none([[:space:]]|$)'
  local balance='(^|[[:space:]])Confidential QUIL coins: [0-9.]+ QUIL \(([0-9]+) base units\) in [0-9]+ coins?'
  STEP=balance
  if [[ ${1:-} == prepare ]]; then
    say 'qclient 正在准备这个钱包的钥匙。' 'qclient is preparing the keys for this wallet.'
  else
    say '正在查已 shield 的币有多少。' 'Checking your shielded balance.'
  fi
  say 'qclient 要扫描整个网络，通常 10 分钟左右。慢的时候可能接近一小时，请保持窗口打开。' \
    'qclient scans the whole network and usually takes about 10 minutes. A slow scan can take close to an hour. Keep this window open.'
  scan_wait wallet_token balance -v || status=$?
  if ((status != 0)) && ! printf '%s\n' "$OUTPUT" | grep -Fxq "$reward_error"; then
    fail '查余额失败。' 'Checking the balance failed.'
  fi
  if [[ $OUTPUT =~ $balance ]] && uint "${BASH_REMATCH[2]}"; then
    BALANCE=$NUMBER
  elif [[ $OUTPUT =~ $none ]]; then
    BALANCE=0
  else
    fail '读不出准确的已 shield 余额。' 'Could not read the exact shielded balance.'
  fi
  if ((RESTORED_WALLET && !BACKUP_CONFIRMED)); then
    backup_wallet local-copy
  elif [[ $OUTPUT == *'Created q-onion-key, the wallet key of this config,'* ]]; then
    backup_wallet external-only
  fi
}

scan_balance() {
  query_balance
  balance_line
}

balance_line() {
  free_coins
  log "balance: $(fmt_quil "$BALANCE") QUIL shielded; $FREE_COUNT legacy coin(s), $(fmt_quil "$FREE_UNITS") QUIL; $WAITING checking, $SHOWN confirmed"
  if ((FREE_COUNT)); then
    done_line "余额：已 shield $(fmt_quil "$BALANCE") QUIL；还有 $FREE_COUNT 笔 legacy 币没 shield，共 $(fmt_quil "$FREE_UNITS") QUIL。" \
      "Balance: $(fmt_quil "$BALANCE") QUIL shielded; $FREE_COUNT legacy coin(s) not shielded yet, $(fmt_quil "$FREE_UNITS") QUIL in total."
  else
    done_line "余额：已 shield $(fmt_quil "$BALANCE") QUIL；没有 legacy 币要 shield。" \
      "Balance: $(fmt_quil "$BALANCE") QUIL shielded; no legacy coins left to shield."
  fi
  ((SHOWN == 0)) || say "另有 $SHOWN 笔已 shield，链上已确认。余额通常要等最多约 1 小时才显示这些币。" \
    "$SHOWN more coin(s) are shielded and confirmed on-chain. The balance can take up to about 1 hour to show them."
  ((WAITING == 0)) || say "另有 $WAITING 笔 shield 结果待核对。不要再 shield 这些币。" \
    "$WAITING more coin(s) are locked while their shield results are being checked. Do not shield them again."
}

backup_wallet() {
  local backup='' candidate root="$HOME/quil-otc-backup"
  STEP=backup
  if [[ $1 == local-copy ]]; then
    for candidate in "$root"/otc-wallet.*; do
      if cmp -s "$WALLET/config.yml" "$candidate/config.yml" &&
        cmp -s "$WALLET/keys.yml" "$candidate/keys.yml"; then
        backup=$candidate
        break
      fi
    done
    if [ -z "$backup" ]; then
      if ! mkdir -p -- "$root" || ! backup=$(mktemp -d "$root/otc-wallet.XXXXXXXX") ||
        ! cp -- "$WALLET/config.yml" "$WALLET/keys.yml" "$backup/" ||
        ! chmod 600 "$backup/config.yml" "$backup/keys.yml"; then
        fail '脚本无法在这台电脑上备份钱包文件。' 'The script could not back up the wallet files on this computer.'
      fi
    fi
    done_line "已在这台电脑上另存一份钱包文件，在 $(short_path "$root")/ 里，名字以 otc-wallet 开头。" \
      "Saved a copy of the wallet files on this computer, in $(short_path "$root")/, in a folder whose name starts with otc-wallet."
  fi
  say "钱包文件夹 $(short_path "$WALLET") 里有两个重要文件：" \
    "The wallet folder $(short_path "$WALLET") holds two important files:"
  say '- config.yml：钱包设置，含 Private Key。' '- config.yml: the wallet settings, including the Private Key.'
  say '- keys.yml：已 shield 的币的钥匙。' '- keys.yml: the keys for your shielded coins.'
  say '警告：把这两个文件另存一份到这台电脑以外，例如 U 盘。丢了 keys.yml，你就动不了已 shield 的币。' \
    'Warning: Back up both files somewhere other than this computer, such as a USB drive. Without keys.yml, you cannot move your shielded QUIL.'
  say '警告：不要把这两个文件发给任何人。拿到这两个文件的人能转走你的币。' \
    'Warning: Never send these files to anyone. Anyone who has them can move your coins.'
  confirm_strict '这两个文件另存好了吗？' 'Have you backed up both files?' \
    'y + 回车 = 已另存好，继续；只按回车 = 退出脚本（之后可以重新运行）：' \
    'y + Enter = backed up, continue; Enter only = quit the script (you can run it again later): ' || exit 0
  BACKUP_CONFIRMED=1
}

operation_id() {
  LC_ALL=C awk '
    $1 == "operation:" && $2 ~ /^0x[[:xdigit:]]+$/ && length($2) == 66 && NF == 2 { print $2; exit }
  '
}

show_operation() {
  local id=${1:-}
  [ -n "$id" ] || id=$(operation_id <<< "${OUTPUT:-}")
  [[ -n $id && $id != - ]] || return 0
  tr_text "链上操作编号：${id}" "Operation ID: $id"
  printf '\n'
}

show_tail() {
  [ -n "$SHIELD_TAIL" ] || return 0
  say 'qclient 最后输出的几行：' 'Last lines from qclient:'
  printf '%s\n' "$SHIELD_TAIL"
}

keep_tail() {
  local line tail_output log_tail
  tail_output=$(printf '%s\n' "${OUTPUT:-}" | tail -n 12)
  SHIELD_TAIL=$(qclient_lines all <<< "$tail_output")
  log_tail=$(LANGUAGE=en qclient_lines all <<< "$tail_output")
  log 'qclient ended without a result line; last lines:'
  printf '%s\n' "$log_tail" | while IFS= read -r line; do log "  ~ $line"; done
}

