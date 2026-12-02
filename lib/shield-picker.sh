explain_shield() {
  ((SHIELD_EXPLAINED)) && return
  SHIELD_EXPLAINED=1
  say '- legacy 币要先 shield，才能转进订单。' "- Legacy coins must be shielded before you can send them to an order's deposit address."
  say '- shield 后，币还在你自己的钱包里，下面叫「已 shield 的币」。' \
    '- After shielding, the coins stay in your own wallet as shielded QUIL.'
  say '- 钱包里的币是一笔一笔的，像钞票，每笔金额不同。' \
    '- The coins in a wallet are separate pieces, like banknotes. Each coin holds a different amount.'
  say '- shield 一次只处理一笔，每笔至少约 15 分钟。' \
    '- The script shields one coin at a time. Each coin takes about 15 minutes or longer.'
}

pick_coins() {
  local rows=$((${#LEGACY_ADDR[@]} + 1)) height top=0 cursor=0 first=1
  local i count total mark pointer
  local -a selected
  free_coins
  height=$(tput lines 2>/dev/null) || height=24
  [[ $height =~ ^[0-9]{1,4}$ ]] || height=24
  height=$((height > 8 ? height - 6 : 2))
  ((height <= rows)) || height=$rows
  for ((i = 1; i < rows; i++)); do selected[i]=0; done
  say '勾选要 shield 的 legacy 币：' 'Select the legacy coins to shield:'
  say '- 按 ↑↓ 移动。' '- Press ↑↓ to move.'
  say '- 按空格勾选或取消。在「全部」上按空格，会勾选全部。' \
    '- Press Space to select or clear a coin. Press Space on "All" to select every coin.'
  ((WAITING == 0)) || say '- [~]：shield 结果待核对，不能勾。' \
    '- [~]: shield result needs checking. You cannot select it.'
  ((SHOWN == 0)) || say '- [✓]：已 shield，链上已确认，列表还没更新，不能勾。' \
    '- [✓]: shielded and confirmed on-chain; the list has not updated yet. You cannot select it.'
  say '- 勾好后，按回车。' '- When you are done, press Enter.'
  case $PICK_BACK in
    menu) say '- 回上一步：什么都不勾，直接按回车（或按 Esc）。' '- To go back, press Enter with nothing selected (or press Esc).' ;;
    amount) say '- 回到「要卖多少？」：什么都不勾，直接按回车（或按 Esc）。' \
      '- To go back to "How much do you want to sell?", press Enter with nothing selected (or press Esc).' ;;
    *) say '- 什么都不勾就按回车（或按 Esc），会退出脚本。' '- If you press Enter with nothing selected (or press Esc), the script quits.' ;;
  esac
  while :; do
    count=0 total=0
    for ((i = 1; i < rows; i++)); do
      if ((selected[i])); then
        count=$((count + 1))
        total=$((total + LEGACY_UNITS[i - 1]))
      fi
    done
    ((cursor >= top)) || top=$cursor
    ((cursor < top + height)) || top=$((cursor - height + 1))
    ((first)) || printf '\033[%dA' "$height"
    first=0
    for ((i = top; i < top + height; i++)); do
      pointer=' '
      ((i != cursor)) || pointer='>'
      mark=' '
      if ((i == 0)); then
        ((FREE_COUNT == 0 || count != FREE_COUNT)) || mark=x
        printf '\r\033[K%s [%s] %s\n' "$pointer" "$mark" "$(tr_text '全部' 'All')"
      else
        case ${LOCK[i - 1]:-} in
          pending|submitted) mark='~' ;;
          confirmed) mark='✓' ;;
          *) ((selected[i] == 0)) || mark=x ;;
        esac
        printf '\r\033[K%s [%s] %s\n' "$pointer" "$mark" \
          "$(tr_text "第 $i 笔：$(fmt_quil "${LEGACY_UNITS[i - 1]}") QUIL" "Coin $i: $(fmt_quil "${LEGACY_UNITS[i - 1]}") QUIL")"
      fi
    done
    printf '\r\033[K%s' "$(tr_text "已选 $count 笔，共 $(fmt_quil "$total") QUIL · 预计至少 $((count * 15)) 分钟" \
      "$count selected, $(fmt_quil "$total") QUIL · at least $((count * 15)) min")"
    read_key || exit 0
    case "$KEY" in
      up) ((cursor == 0)) || cursor=$((cursor - 1)) ;;
      down) ((cursor == rows - 1)) || cursor=$((cursor + 1)) ;;
      space)
        if ((cursor > 0)); then
          [ -n "${LOCK[cursor - 1]:-}" ] || selected[cursor]=$((1 - selected[cursor]))
        else
          for ((i = 1; i < rows; i++)); do
            [ -n "${LOCK[i - 1]:-}" ] || selected[i]=$((count != FREE_COUNT))
          done
        fi ;;
      back) printf '\n'; log 'picker: Esc'; return 1 ;;
      enter)
        ((count)) || { printf '\n'; log 'picked no coins'; return 1; }
        break ;;
    esac
  done
  printf '\n'
  PICKED=()
  for ((i = 1; i < rows; i++)); do
    ((selected[i] == 0)) || PICKED+=("$((i - 1))")
  done
  log "picked $count legacy coin(s), $(fmt_quil "$total") QUIL"
  say "脚本将 shield $count 笔，共 $(fmt_quil "$total") QUIL，预计至少 $((count * 15)) 分钟。" \
    "The script will shield $count coin(s), $(fmt_quil "$total") QUIL in total. Allow at least $((count * 15)) minutes."
}

balance_wait() {
  say '链上已确认。余额通常要等最多约 1 小时，才会显示刚 shield 的币。不用重新 shield，脚本记得这几笔。' \
    'Confirmed on-chain. The balance can take up to about 1 hour to show newly shielded coins. You do not need to shield them again; the script remembers them.'
  if ((BALANCE == 0)); then
    say '现在还没有能转的余额。过 1 小时左右重新运行脚本。' 'There is no balance to send yet. Run the script again in about 1 hour.'
    exit 0
  fi
  MENU=(
    "$(tr_text '用现在的余额继续' 'Continue with the current balance')"$'\n'"$(tr_text "已 shield $(fmt_quil "$BALANCE") QUIL" "$(fmt_quil "$BALANCE") QUIL shielded")"
    "$(tr_text '退出，过一会儿重新运行脚本' 'Quit and run the script again later')"$'\n'"$(tr_text '脚本会记得这几笔' 'The script remembers these shields')"
  )
  menu '接下来做什么？' 'What do you want to do next?'
  ((CHOICE == 0)) || exit 0
}

run_shield() {
  local index shield_number=0 done_count=0 status before=$BALANCE added=0
  local shield_coin shield_units shield_op shield_skipped remaining
  local -a awake=()
  explain_shield
  pick_coins || return 1
  say '- 每笔的网络手续费从这笔的金额里扣，所以 shield 后的金额比原金额略少。' \
    '- The network fee comes out of each coin, so the shielded amount is slightly less than the original.'
  if [ "$OS" = Darwin ]; then
    awake=(caffeinate -i)
  elif command -v systemd-inhibit >/dev/null && systemd-inhibit --list >/dev/null 2>&1; then
    awake=(systemd-inhibit --what=sleep --why='Quilscan OTC shield' --mode=block)
  else
    say '- 先关掉这台电脑的自动睡眠。电脑睡眠会打断 shield。' '- Turn off automatic sleep on this computer first. Sleep interrupts shielding.'
  fi
  say '警告：确认勾选的币都对，再开始。shield 开始后不能撤回。' \
    'Warning: Check that you selected the right coins before you start. Shielding cannot be undone after it starts.'
  confirm_go '现在开始 shield 吗？' 'Start shielding now?' \
    '回车 = 开始 shield；n + 回车 = 这次不 shield：' 'Enter = start shielding; n + Enter = do not shield now: ' || return 1
  STEP=shield
  say '操作编号显示前请保持窗口打开。脚本处理完一笔才开始下一笔。' \
    'Keep this window open until the operation ID appears. The script resolves each shield before starting the next one.'
  for index in "${PICKED[@]}"; do
    shield_number=$((shield_number + 1))
    shield_coin=${LEGACY_ADDR[index]} shield_units=${LEGACY_UNITS[index]} shield_op=''
    OUTPUT='' SHIELD_TAIL='' status=0 shield_skipped=0
    run_wait shield "${awake[@]}" "$QCLIENT" --signature-check=false token shield "$shield_coin" "$shield_units" \
      --public-rpc --config "$WALLET" --wait "$WAIT_SECONDS" --max-fee "$MAX_FEE" -y || status=$?
    ((shield_skipped == 0)) || continue
    RESULT=pending
    if ((status == 0 || WAIT_STOPPED)) && committed shield; then
      RESULT=confirmed
    elif printf '%s\n' "$OUTPUT" | LC_ALL=C grep -Eq '^Error: the (shield|operation)[^:]* was rejected by the global commit'; then
      RESULT=rejected
    elif [ -z "$shield_op" ]; then
      RESULT=unknown
    elif ((WAIT_STOPPED == 0)); then
      if [[ $OUTPUT == *'is not committed after'* ]]; then
        pending_exit "$shield_op" "$WAIT_SECONDS"
      fi
      keep_tail
      say "qclient 没等到结果就结束了。这笔可能已经提交，脚本接着自己查，最多等 $(duration_text "$INCLUSION_WAIT_SECONDS")。这一步只读数据。" \
        "qclient ended before it reported a result. The shield may already be submitted. The script now checks the result itself, for up to $(duration_text "$INCLUSION_WAIT_SECONDS"). This check only reads data."
      check_inclusion "$shield_op" "$INCLUSION_WAIT_SECONDS" shield
    fi
    case $RESULT in
      confirmed)
        state_change "$shield_coin" "$shield_units" confirmed "${shield_op:--}"
        added=$((added + LEGACY_UNITS[index]))
        done_count=$((done_count + 1))
        log "shielded coin $done_count of ${#PICKED[@]}"
        done_line "已 shield $done_count 笔（共 ${#PICKED[@]} 笔）。" "Shielded $done_count of ${#PICKED[@]} coin(s)." ;;
      rejected)
        state_change "$shield_coin" "$shield_units" rejected "${shield_op:--}"
        say_rejected ;;
      unknown)
        keep_tail
        show_tail
        unknown_shield "$shield_coin"
        ((WAIT_STOPPED)) || exit 1 ;;
      *)
        ((WAIT_STOPPED)) || pending_exit "$shield_op" "$INCLUSION_WAIT_SECONDS"
        say "已保存操作编号 ${shield_op}。重新运行脚本并选回同一个钱包，会先查这笔 shield。" \
          "The script saved this shield (operation ID $shield_op). Run it again and select the same wallet to check this shield first." ;;
    esac
    if ((WAIT_STOPPED)); then
      remaining=$((${#PICKED[@]} - shield_number))
      say "脚本已停止。本批次还有 $remaining 笔未发起。重新运行脚本可继续。" \
        "Stopped. Coins left to shield in this batch: $remaining. Run the script again to continue."
      exit 130
    fi
  done
  scan_legacy --config "$WALLET"
  scan_balance
  if ((added && BALANCE < before + added - done_count * MAX_FEE)); then balance_wait; fi
  return 0
}

