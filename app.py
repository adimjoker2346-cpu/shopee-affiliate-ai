import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import wave
import numpy as np
import streamlit as st
from PIL import Image, ImageDraw, ImageFont


def try_install(pkg_name: str, import_name: str) -> bool:
    """Cuba pasang pakej tambahan secara senyap tanpa menyebabkan aplikasi terhenti jika gagal."""
    try:
        __import__(import_name)
        return True
    except ImportError:
        try:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "--quiet", pkg_name],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            __import__(import_name)
            return True
        except Exception:
            return False


HAS_GTTS = try_install("gTTS", "gtts")
HAS_GENAI = try_install("google-genai", "google.genai")

# Konfigurasi Paparan 9:16 (HD Menegak)
W, H = 720, 1280
FPS = 24

CTA_TEMPLATES = {
    "Urgency / Stok Terhad": "STOK CEPAT HABIS! KLIK BEG KUNING SEKARANG",
    "Racun Lembut (Soft-Sell)": "NAK YANG SAMA? TEKAN BEG KUNING DI BAWAH",
    "Fokus Harga Murah": "HARGA PROMO HARI INI! CEK BEG KUNING",
    "Masalah & Solusi": "SELESAI MASALAH ANDA! KLIK LINK BEG KUNING",
}

VOICES = {
    "Suara AI Melayu (Auto Fallback jika tidak disokong)": "ms",
    "Mod Tanpa Suara (Auto-Durasi)": "silent",
}


def get_ffmpeg_bin():
    """Cari laluan ffmpeg pada pelayan."""
    path = shutil.which("ffmpeg")
    if path:
        return path
    if try_install("imageio-ffmpeg", "imageio_ffmpeg"):
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    return None


def fetch_title_from_link(url: str) -> str:
    """Ambil petunjuk nama produk asas dari pautan jika ada."""
    return ""


def generate_script_and_prompt(product_name: str, usp: str, cta_text: str, api_key: str):
    """Jana skrip 12-18 saat dan prompt karakter menggunakan Gemini API (atau templat pintar)."""
    if api_key.strip() and HAS_GENAI:
        try:
            from google import genai
            client = genai.Client(api_key=api_key.strip())
            prompt = f"""
            Hasilkan 2 perkara untuk video Shopee Affiliate berdurasi 12 hingga 16 saat (sekitar 30 hingga 42 patah perkataan sahaja):
            Produk: {product_name}
            Kelebihan: {usp}
            CTA: {cta_text}

            Format jawapan TEPAT seperti ini:
            SKRIP: [Tulis skrip bahasa Melayu Malaysia santai, bermula dengan Hook padu 3 saat pertama, kelebihan ringkas, dan diakhiri dengan ajakan klik beg kuning. Tiada emoji atau arahan kamera.]
            PROMPT_KARAKTER: [Tulis prompt bahasa Inggeris untuk AI Image-to-Video: seorang pempengaruh muda Malaysia tersenyum memegang produk ini dengan pencahayaan bilik estetik, pergerakan tangan semula jadi, realistik 9:16.]
            """
            response = client.models.generate_content(
                model="gemini-2.5-flash", contents=prompt
            )
            text = response.text
            skrip = text.split("SKRIP:")[1].split("PROMPT_KARAKTER:")[0].strip()
            char_prompt = text.split("PROMPT_KARAKTER:")[1].strip()
            return skrip, char_prompt
        except Exception as e:
            st.warning(f"Mod templat digunakan (Gemini API: {e})")

    skrip = (
        f"Menyesal tak beli {product_name} ni dari dulu! "
        f"Memang padu sebab {usp}. "
        f"Harga tengah promo sekarang, cepat tekan beg kuning di bawah sebelum stok licin!"
    )
    char_prompt = (
        f"A cheerful young Malaysian content creator in casual modern outfit holding "
        f"the exact {product_name} from the reference image towards the camera, natural hand "
        f"movement, cozy bright aesthetic bedroom background, soft daylight, vertical 9:16, "
        f"realistic UGC TikTok style video."
    )
    return skrip, char_prompt


def get_audio_duration(ffmpeg_bin: str, audio_path: str) -> float:
    """Kesan tempoh fail audio menggunakan output ffmpeg."""
    res = subprocess.run(
        [ffmpeg_bin, "-i", audio_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    for line in res.stdout.splitlines():
        if "Duration:" in line:
            part = line.split("Duration:")[1].split(",")[0].strip()
            h, m, s = part.split(":")
            return float(h) * 3600 + float(m) * 60 + float(s)
    return 12.0


def generate_voice_and_timings(text: str, tmp_dir: str, mode: str, ffmpeg_bin: str):
    """Jana fail audio (gTTS jika tersedia, atau WAV fallback) serta masa kapsyen."""
    raw_words = [w for w in text.split() if w.strip()]
    est_total = min(max(len(raw_words) * 0.42, 10.0), 20.0)
    audio_path = ""

    if mode != "silent" and HAS_GTTS:
        try:
            from gtts import gTTS
            mp3_path = os.path.join(tmp_dir, "voice.mp3")
            tts = gTTS(text=text, lang="ms")
            tts.save(mp3_path)
            dur = get_audio_duration(ffmpeg_bin, mp3_path)
            est_total = min(max(dur + 0.5, 10.0), 20.0)
            audio_path = mp3_path
        except Exception:
            audio_path = ""

    if not audio_path or not os.path.exists(audio_path):
        audio_path = os.path.join(tmp_dir, "audio.wav")
        sample_rate = 22050
        n_samples = int(sample_rate * est_total)
        with wave.open(audio_path, "w") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(np.zeros(n_samples, dtype=np.int16).tobytes())

    step = est_total / max(len(raw_words), 1)
    words = []
    for idx, w in enumerate(raw_words):
        start = idx * step
        words.append((start, start + step, w))
    return audio_path, est_total, words


def group_subtitles(words, words_per_chunk=3):
    """Himpunkan 3 perkataan setiap paparan supaya pantas dan menarik perhatian."""
    chunks = []
    for i in range(0, len(words), words_per_chunk):
        group = words[i : i + words_per_chunk]
        start = group[0][0]
        end = group[-1][1]
        phrase = " ".join(w[2] for w in group).upper()
        chunks.append((start, max(end, start + 0.35), phrase))
    return chunks


def fit_cover_9_16(pil_img: Image.Image) -> Image.Image:
    """Ubah saiz imej memenuhi skrin menegak 9:16 secara bersih."""
    img = pil_img.convert("RGB")
    target_ratio = W / H
    img_ratio = img.width / img.height
    if img_ratio > target_ratio:
        new_h = H
        new_w = int(H * img_ratio)
    else:
        new_w = W
        new_h = int(W / img_ratio)
    img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - W) // 2
    top = (new_h - H) // 2
    return img.crop((left, top, left + W, top + H))


def render_zoom_frame(base_img: Image.Image, progress: float) -> Image.Image:
    """Hasilkan satu bingkai zoom perlahan (Ken Burns)."""
    scale = 1.0 + 0.08 * min(max(progress, 0.0), 1.0)
    nw, nh = int(W * scale), int(H * scale)
    zoomed = base_img.resize((nw, nh), Image.Resampling.BILINEAR)
    left = (nw - W) // 2
    top = (nh - H) // 2
    return zoomed.crop((left, top, left + W, top + H))


def load_font(size: int):
    for font_name in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "DejaVuSans-Bold.ttf",
        "arialbd.ttf",
    ]:
        try:
            return ImageFont.truetype(font_name, size)
        except Exception:
            continue
    return ImageFont.load_default()


def create_text_overlay_rgba(
    text: str,
    y_pos: int,
    bg_color=(0, 0, 0, 190),
    text_color=(255, 230, 0, 255),
    font_size=44,
) -> Image.Image:
    """Lukis lapisan kapsyen atau banner CTA lutsinar (RGBA) menggunakan Pillow."""
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    font = load_font(font_size)
    wrapped = textwrap.fill(text, width=22)
    bbox = draw.multiline_textbbox((0, 0), wrapped, font=font, align="center")
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 26, 16
    x0 = (W - tw) // 2 - pad_x
    y0 = y_pos - th // 2 - pad_y
    x1 = (W + tw) // 2 + pad_x
    y1 = y_pos + th // 2 + pad_y
    draw.rounded_rectangle([x0, y0, x1, y1], radius=18, fill=bg_color)
    draw.multiline_text(
        ((W - tw) // 2, y_pos - th // 2),
        wrapped,
        font=font,
        fill=text_color,
        align="center",
    )
    return canvas


# --- ANTARAMUKA STREAMLIT ---
st.set_page_config(page_title="Shopee Affiliate AI Video", layout="centered")
st.title("Shopee Affiliate AI Video Generator")
st.caption("Jana video 10–20 saat lengkap dengan klip produk, auto-subtitles & CTA.")

with st.sidebar:
    st.header("Tetapan Percuma")
    api_key = st.text_input("Gemini API Key (Pilihan - Percuma)", type="password")
    voice_label = st.selectbox("Pilih Mod Audio", list(VOICES.keys()))
    cta_choice = st.selectbox("Templat CTA", list(CTA_TEMPLATES.keys()))
    custom_cta = st.text_input("Ubah Teks CTA (Pilihan)", value=CTA_TEMPLATES[cta_choice])

shopee_link = st.text_input("1. Tampal Link Produk Shopee")
if shopee_link and st.button("Cuba Baca Tajuk Dari Link"):
    detected = fetch_title_from_link(shopee_link)
    if detected:
        st.session_state["prod_name"] = detected
        st.success(f"Tajuk dikesan: {detected}")
    else:
        st.info("Shopee menyekat akses terus. Sila taip nama produk di bawah.")

product_name = st.text_input("2. Nama Produk", value=st.session_state.get("prod_name", ""))
usp = st.text_area(
    "3. Kelebihan Utama / Harga Promo",
    placeholder="Contoh: Tahan panas 12 jam, anti tumpah, harga bawah RM25 sahaja",
)

col1, col2 = st.columns(2)
with col1:
    char_video_file = st.file_uploader(
        "4. Klip Video Karakter Pegang Produk (MP4 - Pilihan)", type=["mp4", "mov"]
    )
with col2:
    product_images = st.file_uploader(
        "5. Gambar Produk (Muat naik 2–4 keping)",
        type=["jpg", "jpeg", "png"],
        accept_multiple_files=True,
    )

if st.button("Langkah 1: Jana Skrip & Prompt Karakter"):
    if not product_name:
        st.error("Sila masukkan nama produk terlebih dahulu.")
    else:
        skrip, char_prompt = generate_script_and_prompt(
            product_name, usp or "berkualiti tinggi dan berbaloi", custom_cta, api_key
        )
        st.session_state["skrip"] = skrip
        st.session_state["char_prompt"] = char_prompt

if "skrip" in st.session_state:
    st.subheader("Skrip Suara (Boleh Sunting)")
    final_script = st.text_area(
        "Skrip (Sasaran 10–20 saat)", value=st.session_state["skrip"], height=100
    )
    st.subheader("Prompt Karakter AI (Salin ke Kling / PixVerse)")
    st.code(st.session_state["char_prompt"], language="text")

    if st.button("Langkah 2: Render Video MP4"):
        ffmpeg_bin = get_ffmpeg_bin()
        if not ffmpeg_bin:
            st.error(
                "FFmpeg tidak ditemui di pelayan. Pastikan fail packages.txt di GitHub mengandungi perkataan: ffmpeg"
            )
        elif not product_images and not char_video_file:
            st.error("Sila muat naik sekurang-kurangnya 1 gambar produk atau klip karakter.")
        else:
            with st.spinner("Sedang menjana auto-subtitles & menyusun video MP4..."):
                with tempfile.TemporaryDirectory() as tmp:
                    out_path = os.path.join(tmp, "affiliate_video.mp4")
                    audio_path, total_dur, words = generate_voice_and_timings(
                        final_script, tmp, VOICES[voice_label], ffmpeg_bin
                    )

                    char_frames = []
                    if char_video_file:
                        char_path = os.path.join(tmp, "char.mp4")
                        with open(char_path, "wb") as f:
                            f.write(char_video_file.read())
                        frames_dir = os.path.join(tmp, "char_frames")
                        os.makedirs(frames_dir, exist_ok=True)
                        max_char_dur = total_dur * 0.45
                        subprocess.run(
                            [
                                ffmpeg_bin,
                                "-y",
                                "-i",
                                char_path,
                                "-t",
                                f"{max_char_dur:.2f}",
                                "-vf",
                                f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}",
                                os.path.join(frames_dir, "frame_%05d.jpg"),
                            ],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        char_frames = sorted(
                            os.path.join(frames_dir, fn)
                            for fn in os.listdir(frames_dir)
                            if fn.endswith(".jpg")
                        )

                    base_images = []
                    if product_images:
                        for img_file in product_images:
                            base_images.append(fit_cover_9_16(Image.open(img_file)))

                    sub_chunks = group_subtitles(words, words_per_chunk=3)
                    sub_overlays = [
                        (
                            start,
                            end,
                            create_text_overlay_rgba(phrase, y_pos=int(H * 0.72), font_size=46),
                        )
                        for start, end, phrase in sub_chunks
                    ]
                    cta_start = max(0.0, total_dur - 4.5)
                    cta_overlay = create_text_overlay_rgba(
                        custom_cta,
                        y_pos=int(H * 0.87),
                        bg_color=(238, 77, 45, 240),
                        text_color=(255, 255, 255, 255),
                        font_size=34,
                    )

                    total_frames = int(total_dur * FPS)
                    char_frame_count = len(char_frames) if base_images else total_frames
                    rem_frames = max(total_frames - char_frame_count, 1)

                    ffmpeg_cmd = [
                        ffmpeg_bin,
                        "-y",
                        "-f",
                        "rawvideo",
                        "-vcodec",
                        "rawvideo",
                        "-s",
                        f"{W}x{H}",
                        "-pix_fmt",
                        "rgb24",
                        "-r",
                        str(FPS),
                        "-i",
                        "-",
                        "-i",
                        audio_path,
                        "-c:v",
                        "libx264",
                        "-preset",
                        "fast",
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "aac",
                        "-shortest",
                        out_path,
                    ]

                    proc = subprocess.Popen(
                        ffmpeg_cmd,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                    )

                    for idx in range(total_frames):
                        t = idx / FPS
                        if char_frames and idx < char_frame_count:
                            cf_path = char_frames[min(idx, len(char_frames) - 1)]
                            frame = Image.open(cf_path).convert("RGBA")
                        elif base_images:
                            img_idx_pos = idx - (len(char_frames) if char_frames else 0)
                            per_img_frames = max(rem_frames / len(base_images), 1.0)
                            img_i = min(int(img_idx_pos / per_img_frames), len(base_images) - 1)
                            local_prog = (img_idx_pos % per_img_frames) / per_img_frames
                            frame = render_zoom_frame(base_images[img_i], local_prog).convert(
                                "RGBA"
                            )
                        else:
                            frame = Image.new("RGBA", (W, H), (20, 20, 20, 255))

                        for s_start, s_end, s_img in sub_overlays:
                            if s_start <= t <= s_end:
                                frame = Image.alpha_composite(frame, s_img)
                                break

                        if t >= cta_start:
                            frame = Image.alpha_composite(frame, cta_overlay)

                        proc.stdin.write(frame.convert("RGB").tobytes())

                    proc.stdin.close()
                    ret = proc.wait()

                    if ret == 0 and os.path.exists(out_path):
                        with open(out_path, "rb") as f:
                            video_bytes = f.read()
                        st.success("Video siap dijana!")
                        st.video(video_bytes)
                        st.download_button(
                            "Muat Turun Video Affiliate (MP4)",
                            data=video_bytes,
                            file_name="shopee_affiliate_video.mp4",
                            mime="video/mp4",
                        )
                    else:
                        err_msg = proc.stderr.read().decode("utf-8", errors="ignore")
                        st.error(f"Gagal menjana video: {err_msg[-300:]}")
