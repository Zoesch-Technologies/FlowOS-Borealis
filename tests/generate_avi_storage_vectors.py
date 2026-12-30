"""Restore native FAT32-to-AVI synthetic two-sector fixture from WAV baseline."""
from pathlib import Path
import os,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import generate_avi_vectors as v
data=v.make(1,1,v.tiny[:2]);assert 512<len(data)<1024
p=Path(os.environ["CHECKPOINT"])/"tests/wav_storage_vectors.flow"
s=p.read_text()
s=s.replace('Run mem write u32 with (dst plus 28), 268435455','Run mem write u32 with (dst plus 28), 268435455\n        Run mem write u32 with (dst plus 32), 9\n        Run mem write u32 with (dst plus 36), 268435455')
s=s.replace('Run fixture name with (dst plus 160), "SOUND   WAV", 32, 7,','Run fixture name with (dst plus 192), "VIDEO   AVI", 32, 8, '+str(len(data))+'\n        Run fixture name with (dst plus 160), "SOUND   WAV", 32, 7,')
a=s.index('    Return 0\nEnd definition\n\nDefine fixture check')
block=''
for lba,part in [(4134,data[:512]),(4135,data[512:])]:
    block+=f'    If lba is {lba}\n'+''.join(f'        Run mem write u8 with (dst plus {i}), {b}\n' for i,b in enumerate(part))+'        Return 1\n    End if\n'
s=s[:a]+block+s[a:]
s=s.replace('scan root with (xs,rec,64)), 5','scan root with (xs,rec,64)), 6')
needle='    Run mem write u8 with (rec plus 11), 34'
s=s.replace(needle,f'''    Run fixture check with "FAT_MEDIA_AVI_LOAD", (result of media file load with (fs,xs,(rec plus 160))), 1
    Run fixture check with "FAT_MEDIA_AVI_FORMAT", (result of mem read u64 with (fs plus 144)), 6
    Run fixture check with "FAT_MEDIA_AVI_FRAME_COUNT", (result of mem read u64 with (fs plus 160)), 2
    Run fixture check with "FAT_MEDIA_AVI_RATE", (result of mem read u64 with (fs plus 176)), 5
    Run fixture check with "FAT_MEDIA_AVI_SCALE", (result of mem read u64 with (fs plus 168)), 1
    Run fixture check with "FAT_MEDIA_AVI_DURATION", (result of mem read u64 with (fs plus 200)), 400
    Run fixture check with "FAT_MEDIA_AVI_FIRST_PIXEL", (result of mem read u32 with (result of media file output with (fs))), {0xff000000|42<<16|42<<8|42}
    Set reads to result of mem read u64 with (xs plus 60008)
    Run fixture check with "FAT_MEDIA_AVI_NEXT_FRAME", (result of media file seek with (fs,1)), 1
    Run fixture check with "FAT_MEDIA_AVI_TIMESTAMP", (result of mem read u64 with (fs plus 192)), 200
    Run fixture check with "FAT_MEDIA_AVI_SECOND_PIXEL", (result of mem read u32 with (result of media file output with (fs))), {0xff000000|43<<16|43<<8|43}
    Run fixture check with "FAT_MEDIA_AVI_SEEK_NO_DISK_IO", (result of mem read u64 with (xs plus 60008)), reads
    Run fixture check with "FAT_MEDIA_AVI_SEEK_OUTSIDE", (result of media file seek with (fs,2)), 0
    Run fixture check with "FAT_MEDIA_AVI_SEEK_KEEP_FRAME", (result of mem read u64 with (fs plus 184)), 1
    Run media draw bitmap with ctx,(result of media file output with (fs)),(fs plus 128),1,1
    Run fixture check with "FAT_MEDIA_AVI_FRAME_RENDER", (result of mem read u32 with (screenbuf plus 20)), {0xff000000|43<<16|43<<8|43}
    Run fixture check with "FAT_MEDIA_AVI_PREV_FRAME", (result of media file seek with (fs,0)), 1
    Run fixture check with "FAT_MEDIA_AVI_PREV_PIXEL", (result of mem read u32 with (result of media file output with (fs))), {0xff000000|42<<16|42<<8|42}
    Run fixture check with "FAT_MEDIA_BMP_AFTER_AVI", (result of media file load with (fs,xs,rec)), 1
    Run fixture check with "FAT_MEDIA_AVI_META_CLEARED", (result of mem read u64 with (fs plus 200)), 0
    Run fixture check with "FAT_MEDIA_AVI_NOCROSS_FORMAT_SEEK", (result of media file seek with (fs,1)), 0
'''+needle)
(Path(__file__).resolve().parent/'avi_storage_vectors.flow').write_text(s)
