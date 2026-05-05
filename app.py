"""
🏠 בוני הבית — AI Timelapse Builder
=====================================
תוכנה עם ממשק גרפי שסורקת סרטונים ותמונות,
מנתחת אותם עם AI, ומאפשרת לך לאשר/לדחות קטעים
לפני בניית הסרט הסופי.

התקנה:
  pip install opencv-python Pillow tkinter anthropic tqdm

הרצה:
  python app.py
"""

import os
import sys
import json
import base64
import shutil
import subprocess
import threading
import tempfile
from pathlib import Path
from datetime import datetime
from tkinter import *
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk
import cv2

# ── Anthropic Claude API ────────────────────────────────────────────────────
try:
    import anthropic
    CLAUDE_AVAILABLE = True
except ImportError:
    CLAUDE_AVAILABLE = False

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.heic', '.webp'}
VIDEO_EXTENSIONS = {'.mp4', '.mov', '.avi', '.mkv', '.mts', '.m4v', '.wmv'}

OUTPUT_WIDTH  = 1920
OUTPUT_HEIGHT = 1080
OUTPUT_FPS    = 30
TIMELAPSE_SPEED = 8   # פי כמה מהיר


# ─── עזר: תאריך קובץ ────────────────────────────────────────────────────────

def get_file_date(path: Path) -> datetime:
    if path.suffix.lower() in IMAGE_EXTENSIONS:
        try:
            img = Image.open(path)
            exif = img._getexif() or {}
            for tag_id in (36867, 36868, 306):
                val = exif.get(tag_id)
                if val:
                    return datetime.strptime(val, "%Y:%m:%d %H:%M:%S")
        except Exception:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime)


def collect_files(folder: str):
    root = Path(folder)
    files = []
    for p in root.rglob('*'):
        if p.suffix.lower() in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
            files.append((get_file_date(p), p))
    files.sort(key=lambda x: x[0])
    return files


# ─── עזר: תמונה מייצגת ──────────────────────────────────────────────────────

def extract_thumbnail(path: Path, size=(320, 180)) -> Image.Image:
    ext = path.suffix.lower()
    try:
        if ext in IMAGE_EXTENSIONS:
            img = Image.open(path).convert("RGB")
            img.thumbnail(size)
            return img
        else:
            cap = cv2.VideoCapture(str(path))
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            cap.set(cv2.CAP_PROP_POS_FRAMES, total // 2)
            ret, frame = cap.read()
            cap.release()
            if ret:
                frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                img = Image.fromarray(frame)
                img.thumbnail(size)
                return img
    except Exception:
        pass
    return Image.new("RGB", size, (30, 30, 30))


def image_to_base64(img: Image.Image) -> str:
    import io
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=70)
    return base64.b64encode(buf.getvalue()).decode()


# ─── Claude AI ניתוח ────────────────────────────────────────────────────────

def analyze_clip_with_ai(path: Path, thumb: Image.Image) -> dict:
    """מנתח קטע עם Claude ומחזיר המלצה + תיאור."""
    if not CLAUDE_AVAILABLE or not ANTHROPIC_API_KEY:
        return {"keep": True, "reason": "ניתוח AI לא זמין — הגדר ANTHROPIC_API_KEY", "score": 5}

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    b64 = image_to_base64(thumb)
    ext = path.suffix.lower()
    kind = "תמונה" if ext in IMAGE_EXTENSIONS else "קטע וידאו"

    prompt = f"""אתה עוזר לבניית סרט timelapse של בניית בית.
זוהי {kind} מהתיקייה. שם הקובץ: {path.name}

האם כדאי לכלול את הקטע הזה ב-timelapse?
ענה רק ב-JSON בפורמט הבא (ללא markdown):
{{
  "keep": true/false,
  "score": 1-10,
  "reason": "הסבר קצר בעברית מה נראה בתמונה ולמה כדאי/לא כדאי לכלול",
  "stage": "שלב הבניה (יסודות/שלד/חשמל/אינסטלציה/טיח/גמר/אחר)"
}}

שמור על קטעים שמראים: התקדמות ברורה בבניה, שלבי עבודה משמעותיים, זוויות מעניינות.
דחה: תמונות מטושטשות, קטעים ריקים ללא פעילות, כפילויות ברורות.
"""

    try:
        response = client.messages.create(
            model="claude-opus-4-5",
            max_tokens=300,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                    {"type": "text", "text": prompt}
                ]
            }]
        )
        text = response.content[0].text.strip()
        return json.loads(text)
    except Exception as e:
        return {"keep": True, "reason": f"שגיאת AI: {e}", "score": 5, "stage": "אחר"}


# ─── בניית Timelapse ─────────────────────────────────────────────────────────

def build_timelapse(approved_files: list, output_path: str, progress_cb=None):
    """מרכיב את הסרט הסופי מהקבצים המאושרים."""
    tmp_dir = tempfile.mkdtemp(prefix="timelapse_")
    clips = []

    for i, path in enumerate(approved_files):
        if progress_cb:
            progress_cb(i, len(approved_files), f"מעבד: {path.name}")

        out = os.path.join(tmp_dir, f"clip_{i:05d}.mp4")
        ext = path.suffix.lower()

        if ext in IMAGE_EXTENSIONS:
            cmd = [
                'ffmpeg', '-y', '-loop', '1', '-i', str(path),
                '-vf', f'scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:force_original_aspect_ratio=decrease,'
                       f'pad={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:(ow-iw)/2:(oh-ih)/2:black',
                '-t', '2', '-r', str(OUTPUT_FPS),
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-an', out
            ]
        else:
            cmd = [
                'ffmpeg', '-y', '-i', str(path),
                '-vf', f'setpts=PTS/{TIMELAPSE_SPEED},'
                       f'scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:force_original_aspect_ratio=decrease,'
                       f'pad={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:(ow-iw)/2:(oh-ih)/2:black',
                '-r', str(OUTPUT_FPS),
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-an', out
            ]

        result = subprocess.run(cmd, capture_output=True)
        if result.returncode == 0:
            clips.append(out)

    if not clips:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return False

    # כתוב רשימת קבצים
    list_file = os.path.join(tmp_dir, "list.txt")
    with open(list_file, 'w', encoding='utf-8') as f:
        for c in clips:
            f.write(f"file '{c}'\n")

    if progress_cb:
        progress_cb(len(approved_files), len(approved_files), "מרכיב סרט סופי...")

    cmd = [
        'ffmpeg', '-y', '-f', 'concat', '-safe', '0',
        '-i', list_file, '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
        output_path
    ]
    result = subprocess.run(cmd, capture_output=True)
    shutil.rmtree(tmp_dir, ignore_errors=True)
    return result.returncode == 0


# ─── GUI ─────────────────────────────────────────────────────────────────────

class TimelapseApp:
    DARK_BG    = "#0d0d0d"
    PANEL_BG   = "#161616"
    CARD_BG    = "#1e1e1e"
    ACCENT     = "#e8a020"
    ACCENT2    = "#c0392b"
    TEXT       = "#f0ece4"
    MUTED      = "#888"
    KEEP_COLOR = "#27ae60"
    DROP_COLOR = "#c0392b"

    def __init__(self, root: Tk):
        self.root = root
        self.root.title("🏠 בוני הבית — AI Timelapse Builder")
        self.root.configure(bg=self.DARK_BG)
        self.root.geometry("1100x750")
        self.root.minsize(900, 600)

        self.files = []          # [(date, path)]
        self.current_idx = 0
        self.decisions = {}      # path -> True/False
        self.ai_results = {}     # path -> dict
        self.thumbnails = {}     # path -> PhotoImage
        self.ai_thread = None

        self._build_ui()

    # ── UI ──────────────────────────────────────────────────────────────────

    def _build_ui(self):
        # Header
        hdr = Frame(self.root, bg=self.DARK_BG, pady=14)
        hdr.pack(fill=X)
        Label(hdr, text="🏠  בוני הבית", font=("Georgia", 22, "bold"),
              bg=self.DARK_BG, fg=self.ACCENT).pack(side=RIGHT, padx=24)
        Label(hdr, text="AI Timelapse Builder", font=("Courier New", 11),
              bg=self.DARK_BG, fg=self.MUTED).pack(side=RIGHT)

        # Step 1 — folder picker
        self.step1 = Frame(self.root, bg=self.PANEL_BG, pady=30)
        self.step1.pack(fill=BOTH, expand=True, padx=20, pady=10)
        self._build_step1()

        # Step 2 — review (hidden initially)
        self.step2 = Frame(self.root, bg=self.DARK_BG)
        self._build_step2()

        # Step 3 — export (hidden initially)
        self.step3 = Frame(self.root, bg=self.PANEL_BG)
        self._build_step3()

    def _build_step1(self):
        Label(self.step1, text="בחר תיקיית הבנייה שלך",
              font=("Georgia", 17, "bold"), bg=self.PANEL_BG, fg=self.TEXT).pack(pady=(20, 8))
        Label(self.step1, text="הAI יסרוק את כל הקבצים וינתח מה כדאי לכלול",
              font=("Courier New", 10), bg=self.PANEL_BG, fg=self.MUTED).pack()

        self.folder_var = StringVar()
        row = Frame(self.step1, bg=self.PANEL_BG)
        row.pack(pady=20)
        Entry(row, textvariable=self.folder_var, width=48,
              font=("Courier New", 11), bg=self.CARD_BG, fg=self.TEXT,
              insertbackground=self.ACCENT, relief=FLAT, bd=8).pack(side=LEFT, padx=(0, 8))
        Button(row, text="עיין...", command=self._pick_folder,
               bg=self.ACCENT, fg="black", font=("Georgia", 10, "bold"),
               relief=FLAT, padx=14, pady=6, cursor="hand2").pack(side=LEFT)

        self.api_key_var = StringVar(value=ANTHROPIC_API_KEY)
        Label(self.step1, text="Anthropic API Key (אופציונלי — לניתוח AI):",
              font=("Courier New", 9), bg=self.PANEL_BG, fg=self.MUTED).pack()
        Entry(self.step1, textvariable=self.api_key_var, width=52, show="*",
              font=("Courier New", 10), bg=self.CARD_BG, fg=self.TEXT,
              insertbackground=self.ACCENT, relief=FLAT, bd=6).pack(pady=4)

        Button(self.step1, text="⟶  סרוק ונתח", command=self._start_scan,
               bg=self.ACCENT, fg="black", font=("Georgia", 13, "bold"),
               relief=FLAT, padx=30, pady=10, cursor="hand2").pack(pady=20)

        self.scan_status = Label(self.step1, text="", font=("Courier New", 10),
                                  bg=self.PANEL_BG, fg=self.MUTED)
        self.scan_status.pack()

        self.scan_progress = ttk.Progressbar(self.step1, mode='determinate', length=400)

    def _build_step2(self):
        # Top bar
        top = Frame(self.step2, bg=self.DARK_BG, pady=10)
        top.pack(fill=X, padx=16)

        self.progress_label = Label(top, text="", font=("Georgia", 12, "bold"),
                                     bg=self.DARK_BG, fg=self.ACCENT)
        self.progress_label.pack(side=RIGHT)

        self.stats_label = Label(top, text="", font=("Courier New", 10),
                                  bg=self.DARK_BG, fg=self.MUTED)
        self.stats_label.pack(side=RIGHT, padx=20)

        # Main area
        main = Frame(self.step2, bg=self.DARK_BG)
        main.pack(fill=BOTH, expand=True, padx=16, pady=4)

        # Left — thumbnail + info
        left = Frame(main, bg=self.CARD_BG, bd=0, relief=FLAT)
        left.pack(side=LEFT, fill=BOTH, expand=True, padx=(0, 8))

        self.thumb_label = Label(left, bg=self.CARD_BG)
        self.thumb_label.pack(pady=(20, 8))

        self.clip_name = Label(left, text="", font=("Courier New", 9),
                                bg=self.CARD_BG, fg=self.MUTED)
        self.clip_name.pack()

        self.clip_date = Label(left, text="", font=("Courier New", 9),
                                bg=self.CARD_BG, fg=self.MUTED)
        self.clip_date.pack()

        # Right — AI result + buttons
        right = Frame(main, bg=self.DARK_BG, width=300)
        right.pack(side=RIGHT, fill=Y, padx=(8, 0))
        right.pack_propagate(False)

        Label(right, text="ניתוח AI:", font=("Georgia", 12, "bold"),
              bg=self.DARK_BG, fg=self.ACCENT).pack(anchor=E, pady=(10, 4))

        self.ai_stage = Label(right, text="", font=("Georgia", 10, "italic"),
                               bg=self.DARK_BG, fg=self.ACCENT)
        self.ai_stage.pack(anchor=E)

        self.ai_score = Label(right, text="", font=("Courier New", 24, "bold"),
                               bg=self.DARK_BG, fg=self.TEXT)
        self.ai_score.pack(anchor=E, pady=4)

        self.ai_reason = Label(right, text="", font=("Courier New", 10),
                                bg=self.DARK_BG, fg=self.TEXT,
                                wraplength=270, justify=RIGHT)
        self.ai_reason.pack(anchor=E, pady=8)

        self.ai_rec = Label(right, text="", font=("Georgia", 11, "bold"),
                             bg=self.DARK_BG)
        self.ai_rec.pack(anchor=E, pady=4)

        # Buttons
        btn_frame = Frame(right, bg=self.DARK_BG)
        btn_frame.pack(fill=X, pady=20)

        self.btn_keep = Button(btn_frame, text="✓  כלול", command=lambda: self._decide(True),
                                bg=self.KEEP_COLOR, fg="white", font=("Georgia", 13, "bold"),
                                relief=FLAT, padx=16, pady=10, cursor="hand2")
        self.btn_keep.pack(fill=X, pady=4)

        self.btn_drop = Button(btn_frame, text="✗  דחה", command=lambda: self._decide(False),
                                bg=self.DROP_COLOR, fg="white", font=("Georgia", 13, "bold"),
                                relief=FLAT, padx=16, pady=10, cursor="hand2")
        self.btn_drop.pack(fill=X, pady=4)

        Button(btn_frame, text="⟶  דלג", command=lambda: self._decide(None),
               bg=self.CARD_BG, fg=self.MUTED, font=("Courier New", 10),
               relief=FLAT, padx=16, pady=6, cursor="hand2").pack(fill=X, pady=2)

        # Keyboard shortcuts
        self.root.bind('<Right>', lambda e: self._decide(True))
        self.root.bind('<Left>',  lambda e: self._decide(False))
        self.root.bind('<Down>',  lambda e: self._decide(None))

        Label(right, text="← דחה  |  → כלול  |  ↓ דלג",
              font=("Courier New", 8), bg=self.DARK_BG, fg=self.MUTED).pack()

        # Thumbnail strip (bottom)
        strip_frame = Frame(self.step2, bg=self.PANEL_BG, height=80)
        strip_frame.pack(fill=X, padx=16, pady=6)
        strip_frame.pack_propagate(False)

        self.strip_canvas = Canvas(strip_frame, bg=self.PANEL_BG,
                                    height=76, highlightthickness=0)
        self.strip_canvas.pack(fill=BOTH, expand=True)
        self.strip_inner = Frame(self.strip_canvas, bg=self.PANEL_BG)
        self.strip_canvas.create_window(0, 0, anchor=NW, window=self.strip_inner)

        # Export button
        Button(self.step2, text="🎬  בנה Timelapse", command=self._go_export,
               bg=self.ACCENT, fg="black", font=("Georgia", 12, "bold"),
               relief=FLAT, padx=20, pady=8, cursor="hand2").pack(pady=8)

    def _build_step3(self):
        Label(self.step3, text="🎬  בניית הסרט", font=("Georgia", 18, "bold"),
              bg=self.PANEL_BG, fg=self.ACCENT).pack(pady=20)

        self.export_status = Label(self.step3, text="", font=("Courier New", 11),
                                    bg=self.PANEL_BG, fg=self.TEXT)
        self.export_status.pack()

        self.export_progress = ttk.Progressbar(self.step3, mode='determinate', length=500)
        self.export_progress.pack(pady=12)

        self.export_detail = Label(self.step3, text="", font=("Courier New", 9),
                                    bg=self.PANEL_BG, fg=self.MUTED)
        self.export_detail.pack()

        self.open_btn = Button(self.step3, text="▶  פתח סרט", command=self._open_output,
                                bg=self.KEEP_COLOR, fg="white",
                                font=("Georgia", 12, "bold"), relief=FLAT,
                                padx=20, pady=8, cursor="hand2")

    # ── Logic ────────────────────────────────────────────────────────────────

    def _pick_folder(self):
        folder = filedialog.askdirectory(title="בחר תיקיית הבנייה")
        if folder:
            self.folder_var.set(folder)

    def _start_scan(self):
        folder = self.folder_var.get().strip()
        if not folder or not os.path.isdir(folder):
            messagebox.showerror("שגיאה", "נא לבחור תיקייה תקינה")
            return

        global ANTHROPIC_API_KEY
        ANTHROPIC_API_KEY = self.api_key_var.get().strip()

        self.scan_status.config(text="סורק קבצים...")
        self.scan_progress.pack(pady=8)
        self.root.update()

        self.files = collect_files(folder)
        if not self.files:
            messagebox.showerror("שגיאה", "לא נמצאו קבצים בתיקייה")
            return

        self.scan_status.config(text=f"נמצאו {len(self.files)} קבצים — מנתח עם AI...")
        self.root.update()

        # Run AI analysis in background
        self.ai_thread = threading.Thread(target=self._analyze_all, daemon=True)
        self.ai_thread.start()

    def _analyze_all(self):
        for i, (date, path) in enumerate(self.files):
            self.root.after(0, lambda i=i: self.scan_progress.config(
                value=(i / len(self.files)) * 100))
            self.root.after(0, lambda i=i, p=path: self.scan_status.config(
                text=f"מנתח {i+1}/{len(self.files)}: {p.name}"))

            thumb = extract_thumbnail(path)
            self.thumbnails[path] = thumb
            result = analyze_clip_with_ai(path, thumb)
            self.ai_results[path] = result
            self.decisions[path] = result.get("keep", True)

        self.root.after(0, self._show_review)

    def _show_review(self):
        self.step1.pack_forget()
        self.step2.pack(fill=BOTH, expand=True)
        self.current_idx = 0
        self._build_strip()
        self._show_clip(0)

    def _build_strip(self):
        for w in self.strip_inner.winfo_children():
            w.destroy()
        self.strip_thumbs = []
        for i, (date, path) in enumerate(self.files):
            thumb = self.thumbnails.get(path)
            if thumb:
                small = thumb.copy()
                small.thumbnail((100, 60))
                ph = ImageTk.PhotoImage(small)
                lbl = Label(self.strip_inner, image=ph, bg=self.PANEL_BG,
                             cursor="hand2", bd=2, relief=FLAT)
                lbl.image = ph
                lbl.pack(side=LEFT, padx=2, pady=4)
                lbl.bind("<Button-1>", lambda e, idx=i: self._show_clip(idx))
                self.strip_thumbs.append(lbl)
        self._update_strip()

    def _update_strip(self):
        for i, (date, path) in enumerate(self.files):
            if i >= len(self.strip_thumbs):
                break
            lbl = self.strip_thumbs[i]
            dec = self.decisions.get(path)
            if i == self.current_idx:
                lbl.config(relief=SOLID, bd=2,
                            highlightbackground=self.ACCENT,
                            highlightthickness=2)
            elif dec is True:
                lbl.config(bg="#1a3a1a")
            elif dec is False:
                lbl.config(bg="#3a1a1a")
            else:
                lbl.config(bg=self.PANEL_BG)

    def _show_clip(self, idx):
        if idx < 0 or idx >= len(self.files):
            return
        self.current_idx = idx
        date, path = self.files[idx]

        # Progress
        self.progress_label.config(text=f"{idx+1} / {len(self.files)}")
        kept = sum(1 for v in self.decisions.values() if v is True)
        self.stats_label.config(text=f"מאושרים: {kept}  |  נדחים: {sum(1 for v in self.decisions.values() if v is False)}")

        # Thumbnail
        thumb = self.thumbnails.get(path)
        if thumb:
            display = thumb.copy()
            display.thumbnail((560, 340))
            ph = ImageTk.PhotoImage(display)
            self.thumb_label.config(image=ph)
            self.thumb_label.image = ph

        self.clip_name.config(text=path.name)
        self.clip_date.config(text=date.strftime("%d/%m/%Y %H:%M"))

        # AI result
        ai = self.ai_results.get(path, {})
        score = ai.get("score", "?")
        reason = ai.get("reason", "לא נותח")
        stage  = ai.get("stage", "")
        keep   = ai.get("keep", True)

        color = self.KEEP_COLOR if score and int(score) >= 6 else self.DROP_COLOR
        self.ai_score.config(text=f"{score}/10", fg=color)
        self.ai_reason.config(text=reason)
        self.ai_stage.config(text=stage)

        if keep:
            self.ai_rec.config(text="✓ AI ממליץ לכלול", fg=self.KEEP_COLOR)
        else:
            self.ai_rec.config(text="✗ AI ממליץ לדחות", fg=self.DROP_COLOR)

        # Highlight current decision
        dec = self.decisions.get(path)
        self.btn_keep.config(relief=SOLID if dec is True  else FLAT)
        self.btn_drop.config(relief=SOLID if dec is False else FLAT)

        self._update_strip()

    def _decide(self, keep):
        if not self.files:
            return
        date, path = self.files[self.current_idx]
        if keep is not None:
            self.decisions[path] = keep
        next_idx = self.current_idx + 1
        if next_idx < len(self.files):
            self._show_clip(next_idx)
        else:
            messagebox.showinfo("סיום סקירה", "עברת על כל הקבצים!\nלחץ 'בנה Timelapse' להמשך.")

    def _go_export(self):
        approved = [path for (date, path) in self.files if self.decisions.get(path) is True]
        if not approved:
            messagebox.showerror("שגיאה", "לא נבחרו קבצים לכלול!")
            return

        output = filedialog.asksaveasfilename(
            title="שמור timelapse בשם",
            defaultextension=".mp4",
            filetypes=[("MP4 Video", "*.mp4")],
            initialfile="timelapse_bait.mp4"
        )
        if not output:
            return

        self.output_path = output
        self.step2.pack_forget()
        self.step3.pack(fill=BOTH, expand=True, padx=20, pady=20)
        self.export_status.config(text=f"מעבד {len(approved)} קטעים...")
        self.export_progress.config(maximum=len(approved))
        self.root.update()

        def progress_cb(i, total, msg):
            self.root.after(0, lambda: self.export_progress.config(value=i))
            self.root.after(0, lambda: self.export_detail.config(text=msg))
            self.root.after(0, self.root.update)

        def run():
            ok = build_timelapse(approved, output, progress_cb)
            self.root.after(0, lambda: self._export_done(ok))

        threading.Thread(target=run, daemon=True).start()

    def _export_done(self, ok):
        if ok:
            self.export_status.config(text="✅  הסרט נוצר בהצלחה!", fg=self.KEEP_COLOR)
            self.open_btn.pack(pady=12)
        else:
            self.export_status.config(text="❌  שגיאה ביצירת הסרט", fg=self.DROP_COLOR)
            Label(self.step3, text="וודא ש-ffmpeg מותקן ומוגדר ב-PATH",
                  font=("Courier New", 9), bg=self.PANEL_BG, fg=self.MUTED).pack()

    def _open_output(self):
        import subprocess
        os.startfile(self.output_path)  # Windows


# ─── Main ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    root = Tk()
    root.tk.call('tk', 'scaling', 1.2)
    app = TimelapseApp(root)
    root.mainloop()
