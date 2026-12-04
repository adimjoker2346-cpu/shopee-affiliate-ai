import asyncio
import os
import tempfile
import textwrap
import numpy as np
import requests
import streamlit as st
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont
import edge_tts
from moviepy.editor import (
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
    "Urgency / Stok Terhad": "🔥 STOK CEPAT HABIS! KLIK BEG KUNING SEKARANG 👇",
    "Racun Lembut (Soft-Sell)": "✨ NAK YANG SAMA? TEKAN BEG KUNING DI BAWAH 👇",
    "Fokus Harga Murah": "💸 HARGA PROMO HARI INI! CEK BEG KUNING 👇",
    "Masalah & Solusi": "✅ SELESAI MASALAH ANDA! KLIK LINK BEG KUNING 👇",
}

VOICES = {
    "Yasmin (Perempuan - Melayu Malaysia)": "ms-MY-YasminNeural",
    "Osman (Lelaki - Melayu Malaysia)": "ms-MY-OsmanNeural",
}


def fetch_title_from_link(url: str) -> str:
    """Cuba ambil tajuk asas dari pautan jika dibenarkan pelayan."""
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        res = requests.get(url, headers=headers, timeout=5)
        soup = BeautifulSoup(res.text, "html.parser")
        if soup.title and soup.title.string:
            return soup.title.string.strip()[:80]
    except Exception:
        pass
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

    # Fallback percuma tanpa API key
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


async def synthesize_voice_and_timings(text: str, voice: str, out_mp3: str):
    """Jana audio MP3 percuma dan rekod masa tepat setiap perkataan untuk auto-subtitles."""
    communicate = edge_tts.Communicate(text, voice, rate="+8%")
    words = []
    with open(out_mp3, "wb") as f:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 10_000_000
                dur = chunk["duration"] / 10_000_000
                words.append((start, start + dur, chunk["text"]))
    return words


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


def create_text_overlay(text: str, y_pos: int, bg_color=(0, 0, 0, 190), text_color=(255, 230, 0, 255), font_size=44):
    """Lukis kapsyen atau banner CTA menggunakan Pillow (tiada ralat ImageMagick)."""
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
st.title("🛍️ Shopee Affiliate AI Video Generator")
st.caption("Jana video 10–20 saat lengkap dengan suara Melayu, klip karakter, auto-subtitles & CTA.")

with st.sidebar:
    st.header("⚙️ Tetapan Percuma")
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
usp = st.text_area("3. Kelebihan Utama / Harga Promo", placeholder="Contoh: Tahan panas 12 jam, anti tumpah, harga bawah RM25 sahaja")

col1, col2 = st.columns(2)
with col1:
    char_video_file = st.file_uploader("4. Klip Video Karakter Pegang Produk (MP4 - Pilihan)", type=["mp4", "mov"])
with col2:
    product_images = st.file_uploader("5. Gambar Produk (Muat naik 2–4 keping)", type=["jpg", "jpeg", "png"], accept_multiple_files=True)

if st.button("✍️ Langkah 1: Jana Skrip & Prompt Karakter"):
    if not product_name:
        st.error("Sila masukkan nama produk terlebih dahulu.")
    else:
        skrip, char_prompt = generate_script_and_prompt(product_name, usp or "berkualiti tinggi dan berbaloi", custom_cta, api_key)
        st.session_state["skrip"] = skrip
        st.session_state["char_prompt"] = char_prompt

if "skrip" in st.session_state:
    st.subheader("📝 Skrip Suara (Boleh Sunting)")
    final_script = st.text_area("Skrip (Sasaran 10–20 saat)", value=st.session_state["skrip"], height=100)
    st.subheader("🤖 Prompt Karakter AI (Salin ke Kling / PixVerse)")
    st.code(st.session_state["char_prompt"], language="text")

    if st.button("🎬 Langkah 2: Render Video MP4"):
        if not product_images and not char_video_file:
            st.error("Sila muat naik sekurang-kurangnya 1 gambar produk atau klip karakter.")
        else:
            with st.spinner("Sedang menjana suara, auto-subtitles & menyusun video..."):
                with tempfile.TemporaryDirectory() as tmp:
                    audio_path = os.path.join(tmp, "voice.mp3")
                    out_path = os.path.join(tmp, "affiliate_video.mp4")

                    # 1. Jana suara & masa subtitle
                    words = asyncio.run(
                        synthesize_voice_and_timings(final_script, VOICES[voice_label], audio_path)
                    )
                    audio_clip = AudioFileClip(audio_path)
                    total_dur = min(max(audio_clip.duration + 0.5, 10.0), 20.0)

                    # 2. Bina klip visual (Karakter dahulu, diikuti klip zoom produk)
                    visual_clips = []
                    used_dur = 0.0

                    if char_video_file:
                        char_path = os.path.join(tmp, "char.mp4")
                        with open(char_path, "wb") as f:
                            f.write(char_video_file.read())
                        raw_char = VideoFileClip(char_path).without_audio()
                        char_dur = min(raw_char.duration, total_dur * 0.45)
                        resized_char = raw_char.subclip(0, char_dur).fl_image(
                            lambda frame: np.array(fit_cover_9_16(Image.fromarray(frame)))
                        )
                        visual_clips.append(resized_char)
                        used_dur += char_dur

                    rem_dur = max(total_dur - used_dur, 1.0)
                    if product_images:
                        per_img = rem_dur / len(product_images)
                        for img_file in product_images:
                            pil_img = Image.open(img_file)
                            visual_clips.append(make_zoom_clip(pil_img, per_img))

                    base_video = concatenate_videoclips(visual_clips, method="compose").set_duration(total_dur)

                    # 3. Auto-subtitles + Banner CTA pada 4 saat terakhir
                    layers = [base_video]
                    for start, end, phrase in group_subtitles(words, words_per_chunk=3):
                        sub_img = create_text_overlay(phrase, y_pos=int(H * 0.72), font_size=46)
                        layers.append(
                            ImageClip(sub_img).set_start(start).set_duration(end - start)
                        )

                    cta_start = max(0, total_dur - 4.5)
                    cta_img = create_text_overlay(
                        custom_cta,
                        y_pos=int(H * 0.87),
                        bg_color=(238, 77, 45, 240),  # Warna oren Shopee
                        text_color=(255, 255, 255, 255),
                        font_size=34,
                    )
                    layers.append(
                        ImageClip(cta_img).set_start(cta_start).set_duration(total_dur - cta_start)
                    )

                    final_clip = CompositeVideoClip(layers, size=(W, H)).set_audio(audio_clip)
                    final_clip.write_videofile(
                        out_path, fps=FPS, codec="libx264", audio_codec="aac", logger=None
                    )

                    with open(out_path, "rb") as f:
                        video_bytes = f.read()

                    st.success("Video siap dijana!")
                    st.video(video_bytes)
                    st.download_button(
                        "⬇️ Muat Turun Video Affiliate (MP4)",
                        data=video_bytes,
                        file_name="shopee_affiliate_video.mp4",
                        mime="video/mp4",
                    )
