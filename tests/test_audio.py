import asyncio
import struct

import pytest

from voice_ai_lab.audio import PlaybackBuffer, StreamingResampler, decode_audio, encode_audio, pcm16_to_pcmu, pcmu_to_pcm16


def test_g711_decoding_reference_samples():
    assert pcmu_to_pcm16(b"\xff\x7f\x80\x00\xfe\x7e") == struct.pack("<6h", 0, 0, 32124, -32124, 8, -8)
    assert pcm16_to_pcmu(struct.pack("<5h", 0, 32124, -32124, 8, -8)) == b"\xff\x80\x00\xfe\x7e"
    with pytest.raises(ValueError):
        pcm16_to_pcmu(b"x")


def test_base64_size_and_schema():
    assert decode_audio(encode_audio(b"abc")) == b"abc"
    with pytest.raises(ValueError):
        decode_audio("AAAA@@")
    with pytest.raises(ValueError):
        decode_audio("AAAA", max_bytes=2)


@pytest.mark.parametrize("source_rate,target_rate", [(8000, 24000), (16000, 8000), (24000, 8000)])
def test_streaming_resampling_flushes_to_expected_length(source_rate, target_rate):
    pcm = struct.pack("<h", 1000) * (source_rate // 10)
    stream = StreamingResampler(source_rate, target_rate)
    output = stream.process(pcm[: len(pcm) // 2]) + stream.process(pcm[len(pcm) // 2 :])
    output += stream.process(b"", last=True)
    assert len(output) == 2 * target_rate // 10
    assert abs(struct.unpack_from("<h", output, len(output) // 2)[0] - 1000) <= 8


def test_playback_caps_and_clears_and_pads():
    async def run():
        audio = PlaybackBuffer(max_bytes=320)
        audio.push(b"x" * 161)
        with pytest.raises(BufferError):
            audio.push(b"x" * 160)
        packet = await audio.next_frame()
        assert packet == b"x" * 160
        audio.mark_sent(packet)
        audio.flush_tail()
        assert await audio.next_frame() == b"x" + b"\xff" * 159
        assert audio.clear() == 20
        assert audio.pending_bytes == 0
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(audio.next_frame(), 0.01)

    asyncio.run(run())
