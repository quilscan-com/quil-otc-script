index_pause() {
  local try=$1 left=$INDEX_WAIT_SECONDS chunk
  log "node still indexing: retry $try of $INDEX_TRIES in ${INDEX_WAIT_SECONDS}s"
  printf '\n'
  say 'Quilibrium 网络的服务器刚升级，正在整理数据，所以暂时查不到你的币。' \
    'The Quilibrium network servers were recently upgraded and are reindexing their data. Until they finish, the script cannot see your coins.'
  say '这一步只读数据，你的币没有动。' 'This step only reads data. Your coins did not move.'
  say "脚本 $(duration_text "$left")后自动再查（第 $try 次，共 $INDEX_TRIES 次）。" \
    "The script checks again in $(duration_text "$left") (retry $try of $INDEX_TRIES)."
  say '要退出，按 Ctrl-C。之后重新运行脚本就行。' 'To quit, press Ctrl-C. You can run the script again later.'
  while ((left > 0)); do
    say "  $(duration_text "$left")后再查…" "  Checking again in $(duration_text "$left")…"
    chunk=60
    ((left >= chunk)) || chunk=$left
    sleep "$chunk"
    left=$((left - chunk))
  done
  log "node still indexing: retry $try of $INDEX_TRIES now"
}

scan_failure_line() {
  LC_ALL=C awk '/^Error: / { failure = $0 } END { print failure }' <<< "$OUTPUT"
}

scan_snapshot_outlived() {
  [[ $1 == *'scan stopped at page'* &&
     $1 == *'coin scan snapshot unavailable or expired'* &&
     $1 == *"the node releases a scan's snapshot 60 min after the scan starts"* ]]
}

scan_restart_requested() {
  ! scan_snapshot_outlived "$1" &&
    [[ $1 == *'no longer pinned; restart the scan'* ||
       $1 == *'snapshot unavailable or expired; restart scan'* ]]
}

confirm_more_scans() {
  confirm_strict '扫描又被网络节点中断了。币没动。要继续重试吗？' \
    'The network node interrupted the scan again. Your coins did not move. Try another round?' \
    "y + 回车 = 再试 $SCAN_TRIES 次；只按回车 = 退出：" \
    "Type y and press Enter for $SCAN_TRIES more attempts, or press Enter to quit: "
}

scan_wait() {
  local try=0 scan_attempt=1 scan_limit=$SCAN_TRIES status failure
  while :; do
    status=0
    run_wait scan "$@" || status=$?
    ((status != 0)) || return 0
    failure=$(scan_failure_line)
    if scan_snapshot_outlived "$failure"; then
      fail '你的币没有丢。这次扫描比平时慢，没在节点限定的 60 分钟内扫完。' \
        "Your coins are safe. This scan took longer than usual and did not finish within the node's 60-minute limit." \
        "过一会儿再运行一次脚本。如果还失败，把上面的诊断信息整段发到 ${CONTACT_EMAIL}。" \
        "Wait a little while, then run the script again. If it still fails, email the full diagnostics above to $CONTACT_EMAIL."
    fi
    if scan_restart_requested "$failure"; then
      if ((scan_attempt == scan_limit)); then
        confirm_more_scans || exit 0
        scan_limit=$((scan_limit + SCAN_TRIES))
      fi
      scan_attempt=$((scan_attempt + 1))
      say "网络节点中断了这次扫描。脚本自动重新扫描（第 $scan_attempt 次，最多 $scan_limit 次）。" \
        "The network node interrupted the scan. Restarting the scan (attempt $scan_attempt of $scan_limit)."
      continue
    fi
    [[ $failure == *'still indexing its stored records'* ]] || return "$status"
    if ((try == INDEX_TRIES)); then
      log "node still indexing after $INDEX_TRIES retries"
      fail "Quilibrium 网络的服务器还在整理数据。脚本又查了 $INDEX_TRIES 次，还是查不到你的币。你的币没有动。" \
        "The Quilibrium network servers are still reindexing their data. The script checked again $INDEX_TRIES times and still could not see your coins. Your coins did not move." \
        '过 30 分钟再运行脚本。' 'Run the script again in 30 minutes.'
    fi
    try=$((try + 1))
    index_pause "$try"
  done
}

