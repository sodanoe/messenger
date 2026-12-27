These silent two-second 128×72 test patterns were generated locally using FFmpeg's
testsrc2 filter, not copied from any external video. Reproduce:

    ffmpeg -f lavfi -i 'testsrc2=size=128x72:rate=12:duration=2' -an -c:v libx264 -preset fast -crf 35 -pix_fmt yuv420p -movflags +faststart inline-video.mp4
    ffmpeg -f lavfi -i 'testsrc2=size=128x72:rate=12:duration=2' -an -c:v libvpx -b:v 45k -pix_fmt yuv420p inline-video.webm

The aspect-ratio gate adds silent originals `video-layout-portrait` (144×256),
`video-layout-landscape` (256×144), `video-layout-square` (192×192),
and `video-layout-legacy` (160×90) in the same two formats. Use the same
commands above with the appropriate size and output name. The
`video-layout-*.jpg` posters are the actual first frames of the corresponding
synthetic MP4s; `-webm.jpg` names derive from the WebM. Legacy has no poster:

    ffmpeg -i <synthetic-video>.mp4 -frames:v 1 -q:v 5 video-layout-<shape>.jpg

No audio, external footage, or private content is included.
