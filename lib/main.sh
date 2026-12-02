shield_step() {
  free_coins
  if ((FREE_COUNT == 0)); then
    say_step 4 'shield legacy 币' '这一步把 legacy 币 shield。legacy 币要先 shield，才能转进订单。' \
      'Shield legacy coins' "This step shields your legacy coins. Legacy coins must be shielded before you can send them to an order's deposit address."
    if ((BALANCE == 0)); then
      if ((WAITING)); then
        say '有 shield 结果待核对，现在没有可卖的余额。' 'Shield results still need checking, and there is no balance to sell yet.'
        exit 0
      fi
      if ((SHOWN)); then
        say '已 shield 的币还没显示在余额里，所以现在没有币可卖。过 1 小时左右重新运行脚本。' \
          'Your shielded coins do not show in the balance yet, so there is nothing to sell right now. Run the script again in about 1 hour.'
        exit 0
      fi
      say '这个钱包里没有已 shield 的币，也没有可以 shield 的 legacy 币，所以没有币可卖。' \
        'This wallet has no shielded QUIL and no legacy coins to shield, so there is nothing to sell.'
      say '如果你的币在别的钱包，请重新运行脚本，在第 2 步选那个钱包。' \
        'If your coins are in another wallet, run the script again and choose that wallet in step 2.'
      exit 0
    fi
    done_line '没有 legacy 币要 shield，跳过这一步。' 'No legacy coins to shield. Skipping this step.'
    return
  fi
  say_step 4 'shield legacy 币' '这一步把 legacy 币 shield。' 'Shield legacy coins' 'This step shields your legacy coins.'
  explain_shield
  while :; do
    free_coins
    if ((BALANCE > 0)); then
      ((FREE_COUNT)) || return
      MENU=(
        "$(tr_text '用已 shield 的 QUIL 继续' 'Continue with your shielded QUIL')"$'\n'"$(tr_text "$(fmt_quil "$BALANCE") QUIL，下一步填收币地址" "$(fmt_quil "$BALANCE") QUIL; next, enter the deposit address")"
        "$(tr_text '先 shield 更多 legacy 币' 'Shield more legacy coins first')"$'\n'"$(tr_text "还有 $FREE_COUNT 笔，共 $(fmt_quil "$FREE_UNITS") QUIL" "$FREE_COUNT left, $(fmt_quil "$FREE_UNITS") QUIL")"
        "$(tr_text '退出脚本' 'Quit the script')"
      )
      menu '接下来做什么？' 'What do you want to do next?'
      case $CHOICE in
        0) return ;;
        1) PICK_BACK=menu; run_shield || continue ;;
        *) exit 0 ;;
      esac
    else
      PICK_BACK='exit'
      run_shield || exit 0
    fi
  done
}

pick_language() {
  printf '%s\n' 'Language: English' \
    'Press Enter to continue in English, or type 2 and press Enter to switch to 中文.' \
    '直接回车继续使用英文；输入 2 再回车切换为中文。'
  IFS= read -r ANSWER || ANSWER=''
  LANGUAGE=en
  [[ ! $ANSWER =~ ^[[:space:]]*2[[:space:]]*$ ]] || LANGUAGE=zh
  LANG_PICKED=1
}

main() {
  local BASE WALLET='' NEW_WALLET=0 QCLIENT QCLIENT_VERSION='' OUTPUT='' ANSWER NUMBER KEY CHOICE
  local RESTORED_WALLET=0 BACKUP_CONFIRMED=0 SHIELD_EXPLAINED=0 physical_base rest
  local STEP=startup SYSTEM OS BALANCE RECIPIENT ADDRESS_SHORT AMOUNT
  local -a WALLETS LEGACY_ADDR LEGACY_UNITS PICKED MENU LOCK ST_OWNER ST_COIN ST_UNITS ST_OP ST_STATUS
  local RESULT FREE_COUNT=0 FREE_UNITS=0 WAITING=0 SHOWN=0 PICK_BACK='exit' MENU_BACK=''
  local transfer_row=''
  local origin='^https?://([a-zA-Z0-9.-]+|\[[0-9a-fA-F:]+\])(:[0-9]{1,5})?/?$'
  local usage usage_en='Run with --help to see usage.' lang_given=0
  umask 077
  RUN_START=$SECONDS
  trap script_exit EXIT
  trap script_interrupted INT TERM HUP
  LOG_HOME_P=$(cd -- "$HOME" 2>/dev/null && pwd -P) || LOG_HOME_P=''
  [ "$LOG_HOME_P" != "$HOME" ] || LOG_HOME_P=''
  unset QUILIBRIUM_NETWORK
  export RUST_LOG=off
  OS=$(uname -s)
  SYSTEM=$(uname -smr)
  BASE="$HOME/.quilibrium/configs"
  STATE_FILE="$HOME/quil-otc-backup/shield-state.tsv"
  TRANSFER_STATE="$HOME/quil-otc-backup/transfer-state.tsv"
  [[ ! ${OTC_SCAN_NOTICE_SECONDS:-} =~ ^[0-9]{1,6}$ ]] || SCAN_NOTICE_SECONDS=$OTC_SCAN_NOTICE_SECONDS
  [[ ! ${OTC_CHAIN_NOTICE_SECONDS:-} =~ ^[0-9]{1,6}$ ]] || CHAIN_NOTICE_SECONDS=$OTC_CHAIN_NOTICE_SECONDS
  [[ ! ${OTC_INDEX_WAIT_SECONDS:-} =~ ^[0-9]{1,6}$ ]] || INDEX_WAIT_SECONDS=$OTC_INDEX_WAIT_SECONDS
  [[ ! ${OTC_INCLUSION_WAIT_SECONDS:-} =~ ^[0-9]{1,6}$ ]] || INCLUSION_WAIT_SECONDS=$OTC_INCLUSION_WAIT_SECONDS
  [[ ! ${OTC_INCLUSION_POLL_SECONDS:-} =~ ^[0-9]{1,6}$ ]] || INCLUSION_POLL_SECONDS=$OTC_INCLUSION_POLL_SECONDS
  usage=$(tr_text '用 --help 查看用法。' "$usage_en")
  while (($#)); do
    case "$1" in
      --lang) [ "$#" -ge 2 ] || fail '--lang 后面缺少语言。' '--lang needs a value.' "$usage" "$usage_en"
        LANGUAGE=$2 lang_given=1; shift 2 ;;
      --site) [ "$#" -ge 2 ] || fail '--site 后面缺少网址。' '--site needs a value.' "$usage" "$usage_en"
        SITE=${2%/}; shift 2 ;;
      --help|-h)
        printf '%s\n' 'Usage: quilscan-otc-sell-quil.sh [--lang zh|en] [--site <origin>]' '' \
          '  --lang zh|en     Set the language and skip the prompt.' \
          '                   Without --lang, press Enter for English or type 2 to switch to Chinese.' \
          "  --site <origin>  Quilscan OTC site (default: $SITE)."
        exit 0 ;;
      *) fail "不认识的参数：$1" "Unknown argument: $1" "$usage" "$usage_en" ;;
    esac
  done
  [[ $SITE =~ $origin ]] ||
    fail '--site 不是有效的网址。' '--site is not a valid site address.' \
      '写成 https://域名 这样的形式，或者不加 --site。' 'Use the form https://domain, or leave out --site.'
  case "$OS:$(uname -m)" in
    Darwin:arm64|Linux:x86_64|Linux:aarch64|Linux:arm64) ;;
    *) fail '这台电脑的系统不受支持。' 'This computer is not supported.' \
      '在 Apple 芯片的 Mac 或 64 位 Linux（x86 或 ARM）上运行脚本。' 'Use an Apple silicon Mac or 64-bit Linux (x86 or ARM).' ;;
  esac
  [[ -t 0 && -t 1 ]] ||
    fail '脚本没有在终端窗口里直接运行。' 'The script is not running directly in a terminal window.' \
      '打开「终端」，粘贴网页上的一行命令，然后按回车。' 'Open Terminal, paste the one-line command from the website, and press Enter.'
  ((lang_given)) || pick_language
  log_start
  say "Quilscan OTC · 卖 QUIL · $SCRIPT_VERSION" "Quilscan OTC · Sell QUIL · $SCRIPT_VERSION"
  say '这个脚本带你把 QUIL 转进 Quilscan OTC 订单的收币地址。你只需要按提示粘贴和选择。' \
    'This script walks you through sending QUIL to the deposit address of your Quilscan OTC order. Follow the prompts to enter details and select options.'
  say '安全：qclient 只在这台电脑上用 Private Key 签名。Private Key 不会上传到任何地方。' \
    'Security: qclient signs with your private key on this computer only. Your private key is never uploaded.'
  feedback_line
  FEEDBACK_READY=1
  check_script_version

  say_step 1 '检查 qclient' '脚本先确认这台电脑上有能用的 qclient。qclient 是 Quilibrium 官方的钱包程序，在这台电脑上给转账签名。' \
    'Check qclient' 'The script first checks that this computer has a working qclient. qclient is the official Quilibrium wallet app. It signs your transfer on this computer.'
  ensure_qclient
  set_rpc
  done_line "qclient 已就绪（版本 ${QCLIENT_VERSION}），通过 Quilscan 的服务器 ${RPC%:*} 连上 Quilibrium 网络。" \
    "qclient is ready (version $QCLIENT_VERSION) and connected to the Quilibrium network through the Quilscan public RPC (${RPC%:*})."
  transfer_recheck

  say_step 2 '选要卖币的钱包' '你选一个钱包，脚本从这个钱包转出币。' \
    'Choose the wallet to sell from' 'Choose one wallet. The script sends coins from this wallet.'
  choose_wallet
  if ((NEW_WALLET)); then
    RESTORED_WALLET=1
  elif physical_base=$(cd -- "$BASE" 2>/dev/null && pwd -P); then
    rest=${WALLET#"$physical_base/"}
    if [[ $rest =~ ^otc-restore(-[0-9]+)?$ ]]; then RESTORED_WALLET=1; fi
  fi
  log "wallet: ${WALLET##*/} at $(short_path "$WALLET"), restored=$RESTORED_WALLET"
  done_line "已选钱包 $(wallet_name "$WALLET")，位置 $(short_path "$WALLET")" \
    "Wallet selected: $(wallet_name "$WALLET"), at $(short_path "$WALLET")"
  ((RESTORED_WALLET == 0)) || query_balance prepare

  say_step 3 '查余额' '脚本查这个钱包里有多少 legacy 币（还没 shield 的币）和已 shield 的币。' \
    'Check the balance' "The script checks the wallet's legacy and shielded balances."
  if ((NEW_WALLET == 0)); then
    say '正在查 legacy 币…' 'Looking up legacy coins…'
    scan_legacy --config "$WALLET"
  fi
  recheck_shields
  if ((RESTORED_WALLET)); then balance_line; else scan_balance; fi

  shield_step

  say_step 5 '填入订单的收币地址' "币转到订单的收币地址，就算交给了这笔订单。如果还没下单，先到 $SITE/otc/order 下单，订单页会显示收币地址。" \
    'Enter the order deposit address' "If you have not placed an order yet, place one at $SITE/otc/order first. The order page shows the deposit address. QUIL sent to that address counts toward that order."
  order_address

  say_step 6 '选数量并转账' '你选要卖多少，脚本把这些币转到收币地址。每次转账从余额里扣网络手续费，最多 0.1 QUIL。转账不能撤回。' \
    'Choose the amount and send' 'Choose how much to sell. The script sends that amount to the deposit address. Each transfer pays a network fee of up to 0.1 QUIL from your balance. A transfer cannot be undone.'
  send_to_order
}

main "$@"
