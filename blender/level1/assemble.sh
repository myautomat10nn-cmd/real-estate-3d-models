#!/bin/bash
# 7 shots x 50 frames at 10 fps -> dissolves -> 30 fps motion-interpolated, 1280x720 H.264
set -e
F=/home/claude/blender/anim/frames; O=/home/claude/blender/anim
inputs=""
for k in 0 1 2 3 4 5 6; do
  ffmpeg -y -loglevel error -framerate 10 -start_number $((k*50+1)) -i $F/f_%04d.png -vf "trim=end_frame=50,setpts=PTS-STARTPTS,minterpolate=fps=30:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,scale=1280:720:flags=lanczos" -c:v libx264 -crf 12 -pix_fmt yuv420p $O/shot$k.mp4
  inputs="$inputs -i $O/shot$k.mp4"
done
off=4.13; prev="[0:v]"
for k in 1 2 3 4 5 6; do
  filt="$filt$prev[$k:v]xfade=transition=fade:duration=0.7:offset=$off[v$k];"; prev="[v$k]"; off=$(echo "$off+4.13" | bc)
done
filt="$filt${prev}fade=t=in:st=0:d=0.6,fade=t=out:st=$(echo "$off-0.6+0.7" | bc):d=0.6[out]"
ffmpeg -y -loglevel error $inputs -filter_complex "$filt" -map "[out]" -c:v libx264 -crf 18 -preset slow -pix_fmt yuv420p -movflags +faststart $O/nimfon17-level1-walkthrough.mp4
ffprobe -v error -show_entries format=duration -of csv=p=0 $O/nimfon17-level1-walkthrough.mp4
