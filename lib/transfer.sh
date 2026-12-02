order_address() {
  local hex
  STEP=address
  while :; do
    say '粘贴订单页上的收币地址，然后按回车（q + 回车 = 退出脚本）：' \
      'Paste the deposit address from the order page and press Enter (q + Enter = quit the script):'
    IFS= read -e -r -p '> ' RECIPIENT || exit 0
    if [[ $RECIPIENT == q || $RECIPIENT == Q ]]; then log 'deposit address: quit'; exit 0; fi
    hex=${RECIPIENT#0x}
    if [[ $hex =~ ^[[:xdigit:]]+$ ]] && ((${#hex} >= 9000 && ${#hex} <= 12000 && ${#hex} % 2 == 0)); then
      ADDRESS_SHORT="${RECIPIENT:0:12}…${RECIPIENT: -12}"
      log "deposit address shown: $ADDRESS_SHORT"
      say "这个地址的开头和结尾是 ${ADDRESS_SHORT}。" "First and last characters of the address: $ADDRESS_SHORT."
      say '警告：先和订单页核对地址，再确认。地址不对，币会转到别人那里，追不回来。' \
        'Warning: Compare the address with the order page before you confirm. If the address is wrong, the coins go to someone else and you cannot get them back.'
      if confirm_strict '和订单页上的收币地址一样吗？' 'Does it match the deposit address on the order page?' \
        'y + 回车 = 一样，用这个地址；只按回车 = 重新粘贴：' 'y + Enter = it matches, use this address; Enter only = paste again: '; then
        log "deposit address confirmed: $ADDRESS_SHORT"
        done_line "已确认收币地址 $ADDRESS_SHORT" "Deposit address confirmed: $ADDRESS_SHORT"
        return
      fi
    else
      log "deposit address: not usable (${#RECIPIENT} characters, not logged)"
      say '这个地址不完整，或格式不对。收币地址是很长的一串，由 0 到 9 和 a 到 f 组成。在订单页点「复制」，再粘贴。' \
        'The address is incomplete or has the wrong format. A deposit address is a very long string of 0–9 and a–f. Click Copy on the order page and paste again.'
    fi
  done
}

show_quote() {
  local response price estimate min
  response=$(site_get /otc/api/quote 2>/dev/null) || response=''
  min=$(json_scalar "$response" min_quil '"[0-9]+"|[0-9]+') || min=$MIN_QUIL
  if [[ -n $response ]] &&
    price=$(json_scalar "$response" usdt_per_quil '"[0-9]+(\.[0-9]+)?"|[0-9]+(\.[0-9]+)?'); then
    estimate=$(LC_ALL=C awk -v units="$AMOUNT" -v price="$price" -v factor="$UNITS_PER_QUIL" \
      'BEGIN { printf "%.2f", int(units / factor * price * 100) / 100 }')
    say "按网站现在的参考价，大约 $estimate USDT（以订单页为准）。" \
      "About $estimate USDT at the current quote. The order page shows the final amount."
  else
    say '暂时查不到参考价。金额以订单页为准。' 'The quote is unavailable right now. The order page shows the final amount.'
  fi
  if ((AMOUNT < min * UNITS_PER_QUIL)); then
    say "同一订单累计收到满 $(group_digits "$min") QUIL 后才付款。不够时，你可以之后再转一笔补上。" \
      "An order pays out once its deposits total at least $(group_digits "$min") QUIL. You can top it up with another transfer later."
  fi
}

add_funds() {
  say '已 shield 的币不够付这个数量加手续费。' 'Your shielded balance cannot cover this amount plus the network fee.'
  free_coins
  if ((FREE_COUNT == 0)); then
    say '也没有 legacy 币可以 shield 了。选一个更小的数量，或退出脚本。' 'There are no legacy coins left to shield. Choose a smaller amount or quit the script.'
  else
    say '你可以先 shield 更多 legacy 币，再回来转账。' 'You can shield more legacy coins first, then come back to the transfer.'
    PICK_BACK=amount
    run_shield || return 0
  fi
}

merge_needed_coins() {
  local rows count reported total=0 merged_inputs=0 units addr fee i
  local header='(^|[[:space:]])([0-9]+) unspent coins?, [0-9.]+ QUIL \(([0-9]+) base units\)'
  local fee_line='Estimated fee: [0-9.]+ QUIL \(([0-9]+) base units'
  local -a coin_units coin_addr
  local -a mismatch=('已 shield 的币清单和总数对不上。' 'The shielded coin list does not match its total.')
  [[ $OUTPUT =~ $fee_line ]] && uint "${BASH_REMATCH[1]}" && ((NUMBER <= MAX_FEE)) && fee=$NUMBER || fee=$MAX_FEE
  STEP=coins
  say '这次转账要用的笔数太多，一次转不了。脚本正在重新扫描已 shield 的币，算出最少要合并哪几笔…' \
    'This transfer needs too many coins at once. Rescanning your shielded coins to find the smallest set of coins to merge…'
  scan_wait wallet_token coins -v || fail '扫描已 shield 的币失败。' 'Scanning shielded coins failed.'
  if [[ $OUTPUT =~ $header ]]; then
    count=${BASH_REMATCH[2]}
    reported=${BASH_REMATCH[3]}
  else
    fail '读不出已 shield 的币清单。' 'Could not read the shielded coin list.'
  fi
  rows=$(printf '%s\n' "$OUTPUT" | LC_ALL=C awk '/^0x[[:xdigit:]]+ [0-9]+$/ && length($1) == 66 && !seen[$1]++ { print $2, $1 }' |
    LC_ALL=C sort -k1,1nr -k2,2) || fail "${mismatch[@]}"
  coin_units=() coin_addr=()
  while read -r units addr; do
    [ -n "$addr" ] || continue
    if ! uint "$units" || ((NUMBER == 0 || NUMBER > MAX_UNITS - total)); then
      fail "${mismatch[@]}"
    fi
    total=$((total + NUMBER))
    coin_units+=("$NUMBER")
    coin_addr+=("$addr")
  done <<< "$rows"
  [[ $total == "$reported" && ${#coin_addr[@]} == "$count" ]] || fail "${mismatch[@]}"
  BALANCE=$total
  if ((total < fee || AMOUNT > total - fee)); then return 1; fi

  total=0
  for ((i = 0; i < count && i < 7; i++)); do
    total=$((total + coin_units[i]))
    if ((i == 3 && total >= fee && AMOUNT <= total - fee)); then break; fi
    if ((i >= 4)); then
      merged_inputs=$((i - 2))
      if ((total >= fee + MAX_FEE && AMOUNT <= total - fee - MAX_FEE)); then break; fi
    fi
  done
  if ((merged_inputs == 0)); then
    say '余额刚刚变了。看一下新余额，再选数量。' 'Your balance has changed. Check the new balance and choose an amount again.'
    return 2
  fi
  say "一次转账只能用几笔已 shield 的币。脚本可以先把最大的 $merged_inputs 笔合成 1 笔（merge）。合并后的币还在你自己的钱包里。" \
    "A transfer can use only a few coins at once. The script can first merge your $merged_inputs largest coins into 1 coin. The merged coin stays in your own wallet."
  say '注意：合并要付网络手续费（最多 0.1 QUIL），可能要十几分钟。' \
    'Caution: A merge costs a network fee (up to 0.1 QUIL) and can take 15 minutes or longer.'
  say '警告：合并开始后不能撤回。' 'Warning: A merge cannot be undone after it starts.'
  confirm_go "现在合并这 $merged_inputs 笔吗？" "Merge these $merged_inputs coins now?" \
    '回车 = 开始合并；n + 回车 = 不合并，重新选数量：' 'Enter = start the merge; n + Enter = do not merge, choose the amount again: ' || return 2
  STEP=merge
  if ! run_wait chain wallet_token merge "${coin_addr[@]:0:merged_inputs}" --wait "$WAIT_SECONDS" --max-fee "$MAX_FEE" -y ||
    ! committed merge; then
    fail '合并没有等到确认，可能已经提交。' 'The merge was not confirmed. It may already have been submitted.' \
      "先不要重试。过几分钟，运行 $(check_command)，看合并有没有完成。然后重新运行脚本。" \
        "Do not retry yet. Wait a few minutes, then run $(check_command) to see whether the merge finished. Then run the script again."
  fi
  done_line '合并完成。' 'Merge complete.'
  scan_balance
}

choose_amount() {
  while :; do
    say "已 shield 的余额：$(fmt_quil "$BALANCE") QUIL。" "Shielded balance: $(fmt_quil "$BALANCE") QUIL."
    MENU=(
      "$(tr_text '卖出全部能转的 QUIL' 'Sell your full shielded balance')"$'\n'"$(tr_text '留出最多 0.1 QUIL 作手续费' 'Keeps up to 0.1 QUIL for the network fee')"
      "$(tr_text '我来输入要卖多少 QUIL' 'Enter an amount')"
      "$(tr_text '退出脚本' 'Quit the script')"
    )
    menu '要卖多少？' 'How much do you want to sell?'
    case $CHOICE in
      0)
        if ((BALANCE <= MAX_FEE)); then add_funds; continue; fi
        AMOUNT=$((BALANCE - MAX_FEE))
        log "amount: everything available, $(fmt_quil "$AMOUNT") QUIL"
        return ;;
      1)
        say '输入要卖的 QUIL 数量，例如 15000 或 15000.5。' 'Type the amount of QUIL to sell, for example 15000 or 15000.5.'
        ask '数量 + 回车 = 用这个数量；只按回车 = 回到「要卖多少？」：' \
          'amount + Enter = use this amount; Enter only = go back to "How much do you want to sell?": '
        [ -n "$ANSWER" ] || continue
        if [[ $ANSWER == *,* && ! $ANSWER =~ ^[1-9][0-9]{0,2}(,[0-9]{3})+(\.[0-9]*)?$ ]]; then
          say '逗号只能用于千位分组，例如 1,500 或 15,000.5。请重新输入数量。' \
            'Commas must separate groups of three digits, as in 1,500 or 15,000.5. Type the amount again.'
          continue
        fi
        if ! parse_quil "${ANSWER//,/}"; then
          log 'amount: input not usable (not logged)'
          say '这个数量不能用。数量要大于 0，小数最多 12 位，而且是 0.000000000125 QUIL 的整数倍。重新输入数量。' \
            'Enter an amount greater than zero with up to 12 decimal places, in steps of 0.000000000125 QUIL. Type it again.'
          continue
        fi
        AMOUNT=$NUMBER
        log "amount: typed $(fmt_quil "$AMOUNT") QUIL"
        return ;;
      *) return 1 ;;
    esac
  done
}

transfer_pre_send_error() {
  local line failure=''
  local progress='^confidential scan: [0-9]+ pages, [0-9]+ coins in [0-9]+ s; still reading$'
  local read_retry='^confidential scan: (a page|a record read) failed \(.*\); asking again in [0-9]+ s \([0-9]+/[0-9]+\)$'
  local fee_quote='^Estimated fee: [0-9]+\.[0-9]{12} QUIL \([0-9]+ base units for [0-9]+ bytes of state growth; snapshot frame [0-9]+; [0-9]+ at the snapshot plus [0-9]+% for fee-vote movement before inclusion\)$'
  local fee_busy="^The node's fee quote workers are busy; retrying for up to [0-9]+ s\\.$"
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    case $line in
      'Error: '*)
        [ -z "$failure" ] || return 1
        failure=$line ;;
      'Scanning coins and proving the transfer...'|\
      'Rebuilding spend witnesses from a full coin scan; the node is not told which coins this spends.'|\
      'Spend witnesses will need a second coin scan: '*'.') ;;
      *) [[ $line =~ $progress || $line =~ $read_retry || $line =~ $fee_quote || $line =~ $fee_busy ]] || return 1 ;;
    esac
  done <<< "$OUTPUT"
  [ -n "$failure" ] && printf '%s\n' "$failure"
}

send_to_order() {
  local balance_was status transfer_previous transfer_reserved=0 transfer_op transfer_not_started transfer_started
  local transfer_not_sent='' failure
  local scan_stopped='^Error: scan stopped at page [0-9]+ after [0-9]+ coins in [0-9]+ pages( and [0-9]+ min)?: '
  local scan_status='^Error: status: Unavailable, message: "([^"]*)", details: \[\], metadata: MetadataMap \{ headers: \{.*\} \}$'
  local -a not_sent=('qclient 无法启动，这笔转账未发出。' 'qclient could not start. This transfer was not sent.')
  while :; do
    choose_amount || return 0
    if ((AMOUNT > BALANCE)); then add_funds; continue; fi
    show_quote
    say "脚本将把 $(fmt_quil "$AMOUNT") QUIL 转到 ${ADDRESS_SHORT}，另付网络手续费，最多 0.1 QUIL。" \
      "The script will send $(fmt_quil "$AMOUNT") QUIL to $ADDRESS_SHORT, plus a network fee of up to 0.1 QUIL."
    say '警告：确认数量和地址都对，再转账。转出后不能撤回。' \
      'Warning: Check the amount and the address before you send. A transfer cannot be undone.'
    confirm_strict '现在转账吗？' 'Send now?' \
      'y + 回车 = 开始转账；只按回车 = 不转，重新选数量：' 'y + Enter = start the transfer; Enter only = do not send, choose the amount again: ' || continue
    STEP=transfer
    transfer_previous=$transfer_row
    transfer_started=$SECONDS
    transfer_record "$RECIPIENT" "$AMOUNT" - pending
    transfer_reserved=1
    transfer_op='' status=0 transfer_not_started=''
    run_wait transfer wallet_token transfer "$RECIPIENT" "$AMOUNT" --wait 0 --max-fee "$MAX_FEE" -v -y || status=$?
    transfer_reserved=0
    if [[ $transfer_not_started = registration || $transfer_not_started = exec ]]; then
      transfer_not_sent=$(tr_text "${not_sent[@]}")
      transfer_set_row "$transfer_previous"
      fail "${not_sent[@]}"
    fi
    if ((status == 0 && WAIT_STOPPED == 0)) && [ -n "$transfer_op" ]; then
      say '正在按操作编号查转账结果…' 'Checking the transfer by operation ID…'
      check_inclusion "$transfer_op" "$WAIT_SECONDS" transfer
      if ((WAIT_STOPPED == 0)); then
        case $RESULT in
          confirmed)
            transfer_record "$RECIPIENT" "$AMOUNT" "$transfer_op" confirmed
            log "transfer stage: confirmed after $((SECONDS - transfer_started))s"
            log "transfer committed: $(fmt_quil "$AMOUNT") QUIL to $ADDRESS_SHORT"
            done_line "转账完成：$(fmt_quil "$AMOUNT") QUIL 已转到 ${ADDRESS_SHORT}。" \
              "Transfer confirmed on-chain: $(fmt_quil "$AMOUNT") QUIL sent to $ADDRESS_SHORT."
            show_operation "$transfer_op"
            transfer_orders
            return ;;
          rejected)
            transfer_record "$RECIPIENT" "$AMOUNT" "$transfer_op" rejected
            log "transfer stage: rejected after $((SECONDS - transfer_started))s"
            transfer_rejected
            show_operation "$transfer_op"
            exit 1 ;;
          pending) show_operation "$transfer_op"; transfer_pending; return ;;
          unsupported) show_operation "$transfer_op"; say_unsupported; return ;;
        esac
      fi
    fi
    if ((WAIT_STOPPED)) && [ -n "$transfer_op" ]; then
      show_operation "$transfer_op"
      say '已停止等待。下次运行脚本会核对这笔转账。' 'Stopped waiting. Run the script again to check this transfer.'
      exit 130
    fi
    if ((status == 1 && WAIT_STOPPED == 0)) && [ -z "$transfer_op" ] && failure=$(transfer_pre_send_error); then
      if [[ $failure =~ $scan_stopped ]] ||
         { [[ $failure =~ $scan_status ]] && scan_restart_requested "${BASH_REMATCH[1]}"; }; then
        transfer_set_row "$transfer_previous"
        say '这笔转账没有发出，币没动：qclient 扫描币时中断了。' \
          'This transfer was not sent. Your coins did not move. qclient stopped while scanning coins.'
        if scan_snapshot_outlived "$failure"; then
          say '扫描比平时慢，可以过一会儿再试。' 'The scan took longer than usual. You can try again in a little while.'
        fi
        continue
      fi
      if [[ $failure = 'Error: insufficient node-reported unspent funds' ]]; then
        transfer_set_row "$transfer_previous"
        scan_balance
        add_funds
        continue
      fi
      if [[ $failure = 'Error: cannot fund transfer within the input limit' ]]; then
        transfer_set_row "$transfer_previous"
        balance_was=$BALANCE
        status=0
        merge_needed_coins || status=$?
        if ((status == 1)); then
          add_funds
        elif ((status == 0 && BALANCE < balance_was && AMOUNT > BALANCE - MAX_FEE)); then
          say "合并扣了手续费，余额现在是 $(fmt_quil "$BALANCE") QUIL。按新余额重新选数量。" \
            "The merge fee reduced your balance to $(fmt_quil "$BALANCE") QUIL. Choose an amount using the new balance."
        fi
        continue
      fi
    fi
    fail '转账结果不确定，可能已经提交。' 'The transfer result is unclear. It may already have been submitted.' \
      "先不要重试。到「我的订单」$SITE/otc/status 看有没有到账。如果没到账，把上面的诊断信息发到 ${CONTACT_EMAIL}。" \
        "Do not retry yet. Check My orders at $SITE/otc/status for the deposit. If nothing arrived, send the diagnostics above to $CONTACT_EMAIL." "$transfer_op"
  done
}

