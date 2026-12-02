wait_attempt_prefix() {
  local attempt=${scan_attempt:-1}
  if [[ $1 = scan ]] && ((attempt > 1)); then
    tr_text "第 $attempt 次 · " "Attempt $attempt · "
  fi
}

tty_progress_line() {
  local LC_ALL=C size columns line text i octet width available
  size=$(stty size <&2 2>/dev/null) || size='0 80'
  columns=${size##* }
  [[ $columns =~ ^[1-9][0-9]*$ ]] || columns=80
  for text in "$1" "${2:-}"; do
    [ -n "$text" ] || break
    line="  $text"
    available=$((columns - 1))
    i=0
    while ((i < ${#line} && available > 0)); do
      printf -v octet '%d' "'${line:i:1}"
      octet=$((octet & 255))
      width=$((1 + (octet >= 128)))
      ((width <= available)) || break
      available=$((available - width))
      i=$((i + 1 + (octet >= 192) + (octet >= 224) + (octet >= 240)))
    done
    ((i < ${#line})) || break
  done
  printf '\r\033[K%s' "${line:0:i}" >&2
}

wait_status_line() {
  local zh en elapsed compact=''
  elapsed=$(elapsed_text "$1")
  if [ -n "$scan_progress_key" ]; then
    zh="${scan_progress_line_zh}· $elapsed"
    en="qclient is scanning the network: $scan_progress_en · $elapsed"
    compact="$wait_attempt_label$(tr_text "$scan_progress_zh" "$scan_progress_en")"
  else
    zh="qclient 还在运行，$elapsed"
    en="qclient is still working · $elapsed"
  fi
  if ((WAIT_TTY)); then
    tty_progress_line "$wait_attempt_label$(tr_text "$zh" "$en")" "$compact"
  else
    say "$wait_attempt_label$zh" "$wait_attempt_label$en" >&2
  fi
}

scan_progress_update() {
  local pattern='^confidential scan: ([0-9]+) pages, ([0-9]+) (coins|escrows) in [0-9]+ s; still reading$'
  [[ $1 =~ $pattern ]] || return 1
  [[ $kind = scan || $progress_stage = preparing ]] || return 0
  local pages=${BASH_REMATCH[1]} records=${BASH_REMATCH[2]} type=${BASH_REMATCH[3]} type_zh unit_en key
  key="$pages $records $type"
  [ "$key" != "$scan_progress_key" ] || return 0
  scan_progress_key=$key
  case $type in
    coins) type_zh='币记录'; unit_en='coins' ;;
    escrows) type_zh='托管记录'; unit_en='records' ;;
  esac
  pages=$(group_digits "$pages")
  records=$(group_digits "$records")
  scan_progress_line_zh="qclient 正在扫描全网 ${type}（${type_zh}）：已读 $records 条（$pages 页）"
  scan_progress_zh="已读 $records 条 ${type}（$pages 页）"
  scan_progress_en="$records $unit_en read ($pages pages)"
  log "qclient $WAIT_LABEL: $(LANGUAGE=en wait_attempt_prefix "$kind")$1"
  if ((WAIT_TTY == 0)); then
    if [ "$kind" = scan ]; then
      wait_status_line "$((SECONDS - WAIT_START))"
    else
      operation_progress preparing scan
    fi
  fi
  return 0
}

