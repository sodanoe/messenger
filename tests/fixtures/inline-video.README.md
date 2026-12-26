These silent two-second 128×72 test patterns were generated locally using FFmpeg's
testsrc2 filter, not copied from any external video. Reproduce:

    ffmpeg -f lavfi -i 'testsrc2=size=128x72:rate=12:duration=2' -an -c:v libx264 -preset fast -crf 35 -pix_fmt yuv420p -movflags +faststart inline-video.mp4
    ffmpeg -f lavfi -i 'testsrc2=size=128x72:rate=12:duration=2' -an -c:v libvpx -b:v 45k -pix_fmt yuv420p inline-video.webm
