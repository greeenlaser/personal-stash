# vc

vc - aka video compress - is a simple shell script that compresses videos while retaining original audio quality and video resolution using ffmpeg. It supports paths with --p and quality with --q. The three quality options are balanced, speed and size. Size optimizes for smallest size while taking the longest. If you pass no path it finds the latest modified in current dir, if you pass no quality it uses balanced, vc can be ran with no quality or path arg at all. 
