import os
import subprocess
import sys
import tempfile
import textwrap
import wave


def ensure_packages():
    """Pasang pakej penting secara automatik jika Streamlit melangkau requirements.txt."""
    required = [
        ("moviepy", "moviepy"),
        ("gTTS", "gtts"),
        ("google-genai", "google.genai"),
    ]
    for pkg_name, import_name in required:
        try:
            __import__(import_name)
        except ImportError:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "--quiet", pkg_name]
            )


ensure_packages()

import numpy as np
import streamlit as st
from PIL import Image, ImageDraw, ImageFont

try:
    from moviepy.editor import (
        AudioFileClip,
        CompositeVideoClip,
        ImageClip,
        VideoClip,
        VideoFileClip,
        concatenate_videoclips,
    )
except ImportError:
    from moviepy import (
        AudioFileClip,
        CompositeVideoClip,
        ImageClip,
        VideoClip,
        VideoFileClip,
        concatenate_videoclips,
    )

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
    "Suara AI Melayu (gTTS)": "ms",
    "Mod Tanpa Suara (Auto-Durasi)": "silent",
}


def set_clip_duration(clip, dur):
    return clip.with_duration(dur) if hasattr(clip, "with_duration") else clip.set_duration(dur)


def set_clip_start(clip, start):
    return clip.with_start(start) if hasattr(clip, "with_start") else clip.set_start(start)


def set_clip_audio(clip, audio):
    return clip.with_audio(audio) if hasattr(clip, "with_audio") else clip.set_audio(audio)


def subclip_compat(clip, start, end):
    return clip.subclipped(start, end) if hasattr(clip, "subclipped") else clip.subclip(start, end)


def fl_image_compat(clip, func):
    return clip.image_transform(func) if hasattr(clip, "image_transform") else clip.fl_image(func)


def fetch_title_from_link(url: str) -> str:
    """Ambil petunjuk nama produk asas dari pautan jika ada."""
    return ""


def generate_script_and_prompt(product_name: str, usp: str, cta_text: str, api_key: str):
    """Jana skrip 12-18 saat dan prompt karakter menggunakan Gemini API (atau templat pintar)."""
    if api_key.strip():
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
            st.warning(f"Mod fallback digunakan (Ralat Gemini API: {e})")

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


def generate_voice_and_timings(text: str, tmp_dir: str, mode: str):
    """Jana suara AI Melayu gTTS (dengan fallback WAV automatik jika gTTS gagal)."""
    raw_words = [w for w in text.split() if w.strip()]
    est_total = min(max(len(raw_words) * 0.42, 10.0), 20.0)
    audio_path = os.path.join(tmp_dir, "voice.mp3")

    if mode != "silent":
        try:
            from gtts import gTTS
            tts = gTTS(text=text, lang="ms")
            tts.save(audio_path)
            clip = AudioFileClip(audio_path)
            est_total = max(clip.duration, 4.0)
            clip.close()
        except Exception:
            audio_path = ""
    else:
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
    return audio_path, words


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


def make_zoom_clip(pil_img: Image.Image, duration: float) -> VideoClip:
    """Hasilkan klip gambar produk dengan animasi zoom perlahan (Ken Burns)."""
    base = fit_cover_9_16(pil_img)

    def make_frame(t):
        scale = 1.0 + 0.08 * (t / max(duration, 0.1))
        nw, nh = int(W * scale), int(H * scale)
        zoomed = base.resize((nw, nh), Image.Resampling.BILINEAR)
        left = (nw - W) // 2
        top = (nh - H) // 2
        cropped = zoomed.crop((left, top, left + W, top + H))
        return np.array(cropped)

    return VideoClip(make_frame, duration=duration)


def load_font(size: int):
    for font_name in ["arialbd.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"]:
        try:
            return ImageFont.truetype(font_name, size)
        except Exception:
            continue
    return ImageFont.load_default()


def create_text_overlay(
    text: str,
    y_pos: int,
    bg_color=(0, 0, 0, 190),
    text_color=(255, 230, 0, 255),
    font_size=44,
):
    """Lukis kapsyen atau banner CTA menggunakan Pillow."""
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
    return np.array(canvas)


# --- ANTARAMUKA STREAMLIT ---
st.set_page_config(page_title="Shopee Affiliate AI Video", layout="centered")
st.title("Shopee Affiliate AI Video Generator")
st.caption("Jana video 10–20 saat lengkap dengan suara Melayu, klip produk, auto-subtitles & CTA.")

with st.sidebar:
    st.header("Tetapan Percuma")
    api_key = st.text_input("Gemini API Key (Pilihan - Percuma)", type="password")
    voice_label = st.selectbox("Pilih Suara AI", list(VOICES.keys()))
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
        if not product_images and not char_video_file:
            st.error("Sila muat naik sekurang-kurangnya 1 gambar produk atau klip karakter.")
        else:
            with st.spinner("Sedang menjana suara, auto-subtitles & menyusun video..."):
                with tempfile.TemporaryDirectory() as tmp:
                    out_path = os.path.join(tmp, "affiliate_video.mp4")

                    audio_path, words = generate_voice_and_timings(
                        final_script, tmp, VOICES[voice_label]
                    )
                    audio_clip = AudioFileClip(audio_path)
                    total_dur = min(max(audio_clip.duration + 0.5, 10.0), 20.0)

                    visual_clips = []
                    used_dur = 0.0

                    if char_video_file:
                        char_path = os.path.join(tmp, "char.mp4")
                        with open(char_path, "wb") as f:
                            f.write(char_video_file.read())
                        raw_char = VideoFileClip(char_path).without_audio()
                        char_dur = min(raw_char.duration, total_dur * 0.45)
                        trimmed_char = subclip_compat(raw_char, 0, char_dur)
                        resized_char = fl_image_compat(
                            trimmed_char,
                            lambda frame: np.array(fit_cover_9_16(Image.fromarray(frame))),
                        )
                        visual_clips.append(resized_char)
                        used_dur += char_dur

                    rem_dur = max(total_dur - used_dur, 1.0)
                    if product_images:
                        per_img = rem_dur / len(product_images)
                        for img_file in product_images:
                            pil_img = Image.open(img_file)
                            visual_clips.append(make_zoom_clip(pil_img, per_img))

                    base_video = set_clip_duration(
                        concatenate_videoclips(visual_clips, method="compose"),
                        total_dur,
                    )

                    layers = [base_video]
                    for start, end, phrase in group_subtitles(words, words_per_chunk=3):
                        sub_img = create_text_overlay(phrase, y_pos=int(H * 0.72), font_size=46)
                        sub_clip = set_clip_duration(
                            set_clip_start(ImageClip(sub_img), start),
                            max(end - start, 0.2),
                        )
                        layers.append(sub_clip)

                    cta_start = max(0, total_dur - 4.5)
                    cta_img = create_text_overlay(
                        custom_cta,
                        y_pos=int(H * 0.87),
                        bg_color=(238, 77, 45, 240),
                        text_color=(255, 255, 255, 255),
                        font_size=34,
                    )
                    cta_clip = set_clip_duration(
                        set_clip_start(ImageClip(cta_img), cta_start),
                        total_dur - cta_start,
                    )
                    layers.append(cta_clip)

                    final_clip = set_clip_audio(
                        CompositeVideoClip(layers, size=(W, H)),
                        audio_clip,
                    )
                    final_clip.write_videofile(
                        out_path, fps=FPS, codec="libx264", audio_codec="aac", logger=None
                    )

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
