#!/bin/bash
# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
# convert every camera-day (dvr/<date>/<camera>/*.264) at CRF 40, 3 in parallel
# expects dvr/<date>/<camera>/*.264 under the working directory; set FF to an ffmpeg with libsvtav1+libopus
cd "${YH_WORKDIR:-.}" || exit 1
FF=${FF:-ffmpeg}
mkdir -p out work logs
jobs=()
for d in dvr/*/; do for c in "$d"*/; do
  date=$(basename "$d"); cam=$(basename "$c"); ymd=${date//-/}
  n=$(ls "$c" | grep -c "^[0-9][0-9]${ymd}[0-9]*\.264$")
  [ "$n" -gt 0 ] && jobs+=("$date|$cam")
done; done
printf '%s\n' "${jobs[@]}" > logs/jobs.txt
run_one() {
  IFS='|' read -r date cam <<< "$1"; ymd=${date//-/}
  out="out/${date}_${cam}.mkv"; [ -f "$out" ] && return
  files=$(ls dvr/$date/$cam/[0-9][0-9]${ymd}*.264)
  nice -n 19 python3 -I src/tools/convert_day.py --dec src/build/yh264dec --ffmpeg $FF --crf 40 --threads 6 \
    --work "work/${date}_${cam}" --out "$out" $files > "logs/${date}_${cam}.json" 2> "logs/${date}_${cam}.err" \
    && echo "OK $date $cam" || echo "FAIL $date $cam"
}
export -f run_one; export FF
printf '%s\n' "${jobs[@]}" | xargs -d '\n' -n1 -P3 bash -c 'run_one "$0"'
echo ALLDONE
