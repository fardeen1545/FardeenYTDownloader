"""Unit tests for the native host's pure logic. Run:  python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "host"))
import fardeen_host as host  # noqa: E402

DURATION = 100


def fmt(fid, ext, vcodec="none", acodec="none", **extra):
    return dict(format_id=fid, ext=ext, vcodec=vcodec, acodec=acodec, protocol="https", **extra)


INFO = {
    "duration": DURATION,
    "formats": [
        fmt("sb0", "mhtml", vcodec="none", format_note="storyboard"),
        fmt("140", "m4a", acodec="mp4a.40.2", abr=129, filesize=1_600_000),
        fmt("140-drc", "m4a", acodec="mp4a.40.2", abr=129, filesize=1_600_000),
        fmt("251", "webm", acodec="opus", abr=130, filesize_approx=1_500_000),
        fmt("18", "mp4", vcodec="avc1.42001E", acodec="mp4a.40.2", height=360, width=640, fps=30, tbr=500),
        fmt("137", "mp4", vcodec="avc1.640028", height=1080, width=1920, fps=30, tbr=4000, filesize=40_000_000),
        fmt("399", "mp4", vcodec="av01.0.08M.08", height=1080, width=1920, fps=30, tbr=2500, filesize=25_000_000),
        fmt("248", "webm", vcodec="vp9", height=1080, width=1920, fps=30, tbr=2600, filesize_approx=26_000_000),
        fmt("299", "mp4", vcodec="avc1.64002a", height=1080, width=1920, fps=60, tbr=6000, filesize=60_000_000),
        fmt("313", "webm", vcodec="vp9", height=2160, width=3840, fps=30, tbr=18000),
        fmt("hdr", "webm", vcodec="vp09.02", height=2160, width=3840, fps=30, tbr=20000, dynamic_range="HDR10"),
    ],
}


class BuildOptionsTest(unittest.TestCase):
    def setUp(self):
        self.options = host.build_options(INFO)
        self.by_key = {o["key"]: o for o in self.options}

    def test_order_and_dedup(self):
        keys = [o["key"] for o in self.options]
        self.assertEqual(keys, ["v-2160p-webm", "v-1080p60-mp4", "v-1080p-mp4", "v-1080p-webm",
                                "v-360p-mp4", "a-m4a", "a-mp3"])

    def test_prefers_sdr_and_avc1(self):
        self.assertEqual(self.by_key["v-2160p-webm"]["format"], "313+251")
        self.assertEqual(self.by_key["v-1080p-mp4"]["format"], "137+140")  # avc1 over av01

    def test_combined_size_exact_when_both_exact(self):
        option = self.by_key["v-1080p-mp4"]
        self.assertEqual(option["size"], 41_600_000)
        self.assertFalse(option["approx"])

    def test_approx_flag_propagates(self):
        option = self.by_key["v-1080p-webm"]
        self.assertEqual(option["size"], 27_500_000)
        self.assertTrue(option["approx"])

    def test_bitrate_fallback_is_approx(self):
        option = self.by_key["v-2160p-webm"]  # 18000 kbps x 100 s + opus approx
        self.assertEqual(option["size"], 18000 * 125 * DURATION + 1_500_000)
        self.assertTrue(option["approx"])
        muxed = self.by_key["v-360p-mp4"]
        self.assertEqual(muxed["format"], "18")
        self.assertEqual(muxed["size"], 500 * 125 * DURATION)

    def test_audio_options(self):
        self.assertEqual(self.by_key["a-m4a"]["format"], "140")  # non-DRC preferred
        mp3 = self.by_key["a-mp3"]
        self.assertEqual(mp3["size"], DURATION * host.MP3_KBPS * 125)
        self.assertTrue(mp3["approx"])

    def test_vertical_short_labelled_by_short_side(self):
        info = {"duration": 30, "formats": [
            fmt("140", "m4a", acodec="mp4a", abr=128, filesize=1),
            fmt("137", "mp4", vcodec="avc1", height=1920, width=1080, fps=30, filesize=1)]}
        self.assertEqual(host.build_options(info)[0]["label"], "1080p")

    def test_widescreen_film_uses_youtube_quality_name(self):
        info = {"duration": 30, "formats": [
            fmt("140", "m4a", acodec="mp4a", abr=128, filesize=1),
            fmt("137", "mp4", vcodec="avc1", height=804, width=1920, fps=24, filesize=1, format_note="1080p"),
            fmt("299", "mp4", vcodec="avc1", height=804, width=1920, fps=60, filesize=1, format_note="1080p60")]}
        labels = [o["label"] for o in host.build_options(info) if o["kind"] == "video"]
        self.assertEqual(labels, ["1080p60", "1080p"])


class ProgressTest(unittest.TestCase):
    def test_two_stream_progress_is_combined(self):
        tracker = host.ProgressTracker([{"id": "137", "size": 900}, {"id": "140", "size": 100}])
        self.assertEqual(tracker.update("137", 450, 900, 100, 5)["percent"], 45.0)
        self.assertEqual(tracker.update("137", 900, 900, 100, 0)["percent"], 90.0)
        stats = tracker.update("140", 50, 100, 10, 5)
        self.assertEqual(stats["percent"], 95.0)
        self.assertEqual(stats["eta"], 5)

    def test_parse_progress_line(self):
        self.assertEqual(host.parse_progress_line("FYTD_DL 137 1024 NA 4096 2000.5 3"),
                         ("137", 1024.0, 4096.0, 2000.5, 3.0))
        self.assertIsNone(host.parse_progress_line("[download] 5%"))


class ValidationTest(unittest.TestCase):
    def test_rejects_injection_in_format(self):
        for bad in ["137 --exec calc", "137;rm", "-o/etc/passwd", "", None]:
            with self.assertRaises(host.HostError):
                host.validate_option({"format": bad, "kind": "video", "ext": "mp4"})

    def test_rejects_unknown_ext(self):
        with self.assertRaises(host.HostError):
            host.validate_option({"format": "137", "kind": "video", "ext": "exe"})

    def test_rejects_bad_video_id(self):
        with self.assertRaises(host.HostError):
            host.require_video_id({"video_id": "--exec=calc"})

    def test_outtmpl(self):
        self.assertEqual(host.build_outtmpl("{title} [{id}]", "1080p60"), "%(title)s [%(id)s].%(ext)s")
        self.assertEqual(host.build_outtmpl("../{title} 100%", ""), ".._%(title)s 100%%.%(ext)s")
        self.assertEqual(host.build_outtmpl("{title} {quality}", "1080p60"), "%(title)s 1080p60.%(ext)s")
        self.assertEqual(host.build_outtmpl("", ""), "%(title)s [%(id)s].%(ext)s")


class OtherSitesTest(unittest.TestCase):
    def test_require_target(self):
        self.assertEqual(host.require_target({"video_id": "dQw4w9WgXcQ"}),
                         "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        url = "https://www.tiktok.com/@user/video/7714103616696667423"
        self.assertEqual(host.require_target({"url": url}), url)
        for bad in ["file:///etc/passwd", "-o x", "https://a b", "javascript:alert(1)", "", None, "x" * 3000]:
            with self.assertRaises(host.HostError):
                host.require_target({"url": bad})

    def test_playlist_link_is_described_as_playlist(self):
        info = {"_type": "playlist", "title": "tiktok", "entries": [{"url": "https://x"}]}
        self.assertEqual(host.describe(info, None, "https://www.tiktok.com/@tiktok")["kind"], "playlist")

    def test_tiktok_formats(self):
        info = {"id": "77", "title": "clip", "uploader": "tiktok", "thumbnail": "https://p16/x.jpg", "duration": 9,
                "formats": [
                    fmt("download", "mp4", vcodec="h264", acodec="aac"),  # watermarked, no size info
                    fmt("bytevc1_720p-0", "mp4", vcodec="h265", acodec="aac", width=720, height=1280, tbr=600, filesize=3),
                    fmt("h264_720p-0", "mp4", vcodec="h264", acodec="aac", width=720, height=1280, tbr=500, filesize=5),
                    fmt("bytevc1_1080p-0", "mp4", vcodec="h265", acodec="aac", width=1080, height=1920, filesize=7),
                    fmt("weird=id", "mp4", vcodec="h264", acodec="aac", width=480, height=854, filesize=1)]}
        result = host.describe(info, None, "https://www.tiktok.com/@tiktok/video/77")
        self.assertEqual(result["thumbnail"], "https://p16/x.jpg")
        by_label = {o["label"]: o["format"] for o in result["options"]}
        self.assertEqual(by_label, {"1080p": "bytevc1_1080p-0", "720p": "h264_720p-0"})  # h264 wins; bad id dropped

    def test_best_fallback_when_no_heights(self):
        info = {"duration": 5, "formats": [fmt("hd", "mp4", vcodec="avc1", acodec="aac")]}
        self.assertEqual([o["key"] for o in host.build_options(info)], ["v-best"])
        host.validate_option(host.build_options(info)[0])  # the fallback passes the host's own validation

    def test_cookie_file(self):
        cookies = [{"domain": ".tiktok.com", "path": "/", "name": "ttwid", "value": "abc", "secure": True,
                    "expires": 1900000000.7},
                   {"domain": "www.tiktok.com", "path": "/", "name": "sess", "value": "x"},
                   {"domain": ".tiktok.com", "path": "/", "name": "evil", "value": "a\tb\nc"},
                   {"domain": "www.tiktok.com", "path": "/", "name": "_waftokenid", "value": "browser-bound"},
                   {"domain": "bad domain", "name": "n", "value": "v"}, "junk"]
        args, path = host.site_auth({"cookies": cookies, "user_agent": "Mozilla/5.0 Test"})
        try:
            self.assertEqual(args, ["--user-agent", "Mozilla/5.0 Test", "--cookies", path])
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
            self.assertEqual(lines[1:], [".tiktok.com\tTRUE\t/\tTRUE\t1900000000\tttwid\tabc",
                                         "www.tiktok.com\tFALSE\t/\tFALSE\t0\tsess\tx"])
        finally:
            host.remove_file(path)
        self.assertEqual(host.site_auth({}), ([], None))
        self.assertEqual(host.site_auth({"user_agent": "UA 1"}), (["--user-agent", "UA 1"], None))  # TikTok needs only this
        self.assertEqual(host.site_auth({"user_agent": "bad\nUA"}), ([], None))


class ChannelTest(unittest.TestCase):
    def test_format_args(self):
        self.assertEqual(host.channel_format_args("1080"), ["-S", "res:1080,ext:mp4:m4a", "--merge-output-format", "mp4"])
        self.assertEqual(host.channel_format_args("best")[1], "res,ext:mp4:m4a")
        self.assertEqual(host.channel_format_args("mp3"),
                         ["-f", "ba/b", "-x", "--audio-format", "mp3", "--audio-quality", "192K"])

    def test_folder_name(self):
        self.assertEqual(host.safe_folder_name("Mr: Beast/Clips"), "Mr_ Beast_Clips")
        for empty in ["", "..", " . ", None]:
            self.assertEqual(host.safe_folder_name(empty), "Channel")

    def test_progress_counts_whole_channel(self):
        stats = {"percent": 50.0, "speed": 1000}
        event = host.channel_progress("j", stats, 3, 10)
        self.assertEqual((event["percent"], event["item"], event["count"]), (35.0, 4, 10))
        self.assertEqual(host.channel_progress("j", stats, 10, 10)["item"], 10)

    def test_cookie_files_are_tracked_until_removed(self):
        _, path = host.site_auth({"cookies": [{"domain": ".a.com", "path": "/", "name": "n", "value": "v"}]})
        self.assertIn(path, host.COOKIE_FILES)
        host.remove_file(path)
        self.assertNotIn(path, host.COOKIE_FILES)
        self.assertFalse(os.path.exists(path))

    def test_rejects_bad_quality(self):
        with self.assertRaises(host.HostError):
            host.download_channel({"quality": "--exec calc", "url": "https://x.com/a"}, None)


class InstagramTest(unittest.TestCase):
    def test_gallery_lines(self):
        saved = os.path.abspath("nasa/1.jpg")
        self.assertEqual(host.parse_gallery_line(saved), saved)
        self.assertEqual(host.parse_gallery_line("# " + saved), saved)  # already downloaded
        self.assertIsNone(host.parse_gallery_line("[instagram][error] HttpError: '401 Unauthorized'"))

    def test_instagram_links_skip_ytdlp(self):
        info = host.get_formats({"url": "https://www.instagram.com/nasa/"})
        self.assertEqual((info["kind"], info["photos"], info["title"]), ("playlist", True, "@nasa"))
        self.assertEqual(host.get_formats({"url": "https://www.instagram.com/p/DAxkP8kxJXy/"})["title"], "Instagram post")

    def test_instagram_needs_login_cookie(self):
        params = {"url": "https://www.instagram.com/nasa/", "job_id": "ig-test-0001", "folder": os.path.abspath("."),
                  "cookies": [{"name": "csrftoken", "value": "x", "domain": ".instagram.com"}]}
        with self.assertRaises(host.HostError) as ctx:
            host.download_channel(params, None)
        self.assertEqual(ctx.exception.code, "LOGIN_REQUIRED")
        self.assertFalse(host.has_cookie({"cookies": "sessionid"}, "sessionid"))


class ClassifyErrorTest(unittest.TestCase):
    def test_known_errors(self):
        cases = {
            "ERROR: [youtube] x: Private video. Sign in if you've been granted access": "PRIVATE",
            "ERROR: [youtube] x: Sign in to confirm your age. This video may be inappropriate": "AGE_RESTRICTED",
            "ERROR: [youtube] x: Join this channel to get access to members-only content": "MEMBERS_ONLY",
            "ERROR: [youtube] x: This live event will begin in 3 hours.": "LIVE",
            "ERROR: [youtube] x: The uploader has not made this video available in your country": "REGION_BLOCKED",
            "ERROR: [youtube] x: This video is unavailable": "REMOVED",
            "ERROR: You have requested merging of multiple formats but ffmpeg is not installed": "FFMPEG_MISSING",
            "ERROR: unable to write data: [Errno 28] No space left on device": "DISK_FULL",
            "ERROR: [TikTok] 77: Unexpected response from webpage request; please report": "TIKTOK_BLOCKED",
            "ERROR: Unsupported URL: https://example.com/": "UNSUPPORTED",
            "[instagram][error] HttpError: '401 Unauthorized' for 'https://www.instagram.com/api/v1/'": "LOGIN_REQUIRED",
            "[instagram][error] HttpError: '429 Too Many Requests'": "RATE_LIMITED",
        }
        for text, code in cases.items():
            self.assertEqual(host.classify_error(text)[0], code, text)

    def test_unknown_error_keeps_message(self):
        self.assertEqual(host.classify_error("ERROR: something odd"), ("YTDLP_ERROR", "something odd"))
        self.assertEqual(host.classify_error("[instagram][error] NotFoundError: gone"), ("YTDLP_ERROR", "NotFoundError: gone"))


if __name__ == "__main__":
    unittest.main()
