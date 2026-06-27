from pathlib import Path
from tkinter import Tk, Toplevel, Canvas, Button, PhotoImage
import threading
import webbrowser
import time
import pyautogui as pag
import teclado
import calculadora
import interface_google
import interface_youtube


_visual_cursor_lock = threading.Lock()
_visual_cursor_position = None
_visual_cursor_enabled = True


def set_visual_cursor_enabled(enabled):
    global _visual_cursor_enabled
    with _visual_cursor_lock:
        _visual_cursor_enabled = bool(enabled)


def update_visual_cursor(x, y):
    global _visual_cursor_position
    with _visual_cursor_lock:
        _visual_cursor_position = (int(x), int(y))


def _get_visual_cursor_state():
    with _visual_cursor_lock:
        return _visual_cursor_enabled, _visual_cursor_position


class Interface:
    def __init__(self):
        self.window = Tk()
        self.window.title("EyesOn")
        self.window.geometry("1920x1080")
        self.window.configure(bg="#FFFFFF", cursor="crosshair")
        self.window.resizable(False, False)

        self.main()
        self._create_visual_cursor()

        self.window.mainloop()

    def _create_visual_cursor(self):
        self.cursor_size = 34
        self.cursor_offset = 18
        self.cursor_window = Toplevel(self.window)
        self.cursor_window.withdraw()
        self.cursor_window.overrideredirect(True)
        self.cursor_window.attributes("-topmost", True)
        self.cursor_window.attributes("-alpha", 0.92)
        self.cursor_window.configure(bg="#111111")
        self.cursor_window.resizable(False, False)

        cursor_canvas = Canvas(
            self.cursor_window,
            width=self.cursor_size,
            height=self.cursor_size,
            bg="#111111",
            bd=0,
            highlightthickness=0,
        )
        cursor_canvas.pack()
        cursor_canvas.create_oval(3, 3, 30, 30, outline="#ffff00", width=4)
        cursor_canvas.create_line(17, 0, 17, 34, fill="#ffff00", width=2)
        cursor_canvas.create_line(0, 17, 34, 17, fill="#ffff00", width=2)
        cursor_canvas.create_oval(13, 13, 21, 21, fill="#ff006e", outline="")
        self.window.after(16, self._refresh_visual_cursor)

    def _refresh_visual_cursor(self):
        try:
            enabled, position = _get_visual_cursor_state()
            if not enabled or position is None:
                self.cursor_window.withdraw()
            else:
                screen_width = self.window.winfo_screenwidth()
                screen_height = self.window.winfo_screenheight()
                x, y = position
                marker_x = x + self.cursor_offset
                marker_y = y + self.cursor_offset
                if marker_x + self.cursor_size >= screen_width:
                    marker_x = x - self.cursor_size - self.cursor_offset
                if marker_y + self.cursor_size >= screen_height:
                    marker_y = y - self.cursor_size - self.cursor_offset
                marker_x = max(0, marker_x)
                marker_y = max(0, marker_y)
                self.cursor_window.geometry(
                    f"{self.cursor_size}x{self.cursor_size}+{marker_x}+{marker_y}"
                )
                self.cursor_window.deiconify()
                self.cursor_window.lift()
            self.window.after(16, self._refresh_visual_cursor)
        except Exception:
            return

    def main(self):
        OUTPUT_PATH = Path(__file__).parent
        ASSETS_PATH = OUTPUT_PATH / Path("./interfacev4/assets/frame0")

        pag.moveTo(1595, 345)
        def relative_to_assets(path: str) -> Path:
            return ASSETS_PATH / Path(path)

        canvas = Canvas(
            self.window,
            bg="#FFFFFF",
            height=1080,
            width=1920,
            bd=0,
            highlightthickness=0,
            relief="ridge"
        )
        canvas.place(x=0, y=0)

        self.image_image_1 = PhotoImage(file=relative_to_assets("image_1.png"))
        canvas.create_image(960.0, 540.0, image=self.image_image_1)

        self.button_image_1 = PhotoImage(file=relative_to_assets("button_1.png"))
        Button(
            self.window,
            image=self.button_image_1,
            borderwidth=0,
            highlightthickness=0,
            command=self.window.destroy,
            relief="flat"
        ).place(x=1426.0, y=216.0, width=319.0, height=204.0)

        self.button_image_2 = PhotoImage(file=relative_to_assets("button_2.png"))
        Button(
            self.window,
            image=self.button_image_2,
            borderwidth=0,
            highlightthickness=0,
            command=self.screen1,
            relief="flat"
        ).place(x=960.0, y=216.0, width=305.0, height=204.0)

        self.button_image_3 = PhotoImage(file=relative_to_assets("button_3.png"))
        Button(
            self.window,
            image=self.button_image_3,
            borderwidth=0,
            highlightthickness=0,
            command=self.screen2,
            relief="flat"
        ).place(x=960.0, y=540.0, width=305.0, height=192.0)

        self.button_image_4 = PhotoImage(file=relative_to_assets("button_4.png"))
        Button(
            self.window,
            image=self.button_image_4,
            borderwidth=0,
            highlightthickness=0,
            command=lambda: print("Zona Morta"),
            relief="flat"
        ).place(x=1426.0, y=540.0, width=319.0, height=192.0)

    def screen1(self):
        OUTPUT_PATH = Path(__file__).parent
        ASSETS_PATH = OUTPUT_PATH / Path(r"./interfacev4/assets/frame1")

        def relative_to_assets(path: str) -> Path:
            return ASSETS_PATH / Path(path)

        pag.moveTo(1595, 265)
        canvas = Canvas(
            self.window,
            bg="#FFFFFF",
            height=1080,
            width=1920,
            bd=0,
            highlightthickness=0,
            relief="ridge"
        )
        canvas.place(x=0, y=0)

        self.image_image_1 = PhotoImage(file=relative_to_assets("image_1.png"))
        canvas.create_image(960.0, 540.0, image=self.image_image_1)

        self.button_image_1 = PhotoImage(file=relative_to_assets("button_1.png"))
        Button(
            self.window,
            image=self.button_image_1,
            borderwidth=0,
            highlightthickness=0,
            command=self.main,
            relief="flat"
        ).place(x=1426.0, y=131.0, width=317.0, height=212.0)

        self.button_image_2 = PhotoImage(file=relative_to_assets("button_2.png"))
        Button(
            self.window,
            image=self.button_image_2,
            borderwidth=0,
            highlightthickness=0,
            command=lambda: interface_google.run_interface_google(),
            relief="flat"
        ).place(x=945.0, y=131.0, width=311.0, height=212.0)

        self.button_image_3 = PhotoImage(file=relative_to_assets("button_3.png"))
        Button(
            self.window,
            image=self.button_image_3,
            borderwidth=0,
            highlightthickness=0,
            command=lambda: interface_youtube.run_interface_youtube(),
            relief="flat"
        ).place(x=945.0, y=455.0, width=311.0, height=210.0)

        self.button_image_4 = PhotoImage(file=relative_to_assets("button_4.png"))
        Button(
            self.window,
            image=self.button_image_4,
            borderwidth=0,
            highlightthickness=0,
            command=self.opennetflix,
            relief="flat"
        ).place(x=1426.0, y=455.0, width=328.0, height=210.0)

        self.button_image_5 = PhotoImage(file=relative_to_assets("button_5.png"))
        Button(
            self.window,
            image=self.button_image_5,
            borderwidth=0,
            highlightthickness=0,
            command=self.closetabs_,
            relief="flat"
        ).place(x=1421.0, y=778.0, width=322.0, height=215.0)

        self.button_image_6 = PhotoImage(file=relative_to_assets("button_6.png"))
        Button(
            self.window,
            image=self.button_image_6,
            borderwidth=0,
            highlightthickness=0,
            command=self.opentwitter,
            relief="flat"
        ).place(x=945.0, y=778.0, width=311.0, height=215.0)

    def screen2(self):
        OUTPUT_PATH = Path(__file__).parent
        ASSETS_PATH = OUTPUT_PATH / Path(r"./interfacev4/assets/frame2")

        def relative_to_assets(path: str) -> Path:
            return ASSETS_PATH / Path(path)

        pag.moveTo(1595, 265)

        canvas = Canvas(
            self.window,
            bg="#FFFFFF",
            height=1080,
            width=1920,
            bd=0,
            highlightthickness=0,
            relief="ridge"
        )
        canvas.place(x=0, y=0)

        self.image_image_1 = PhotoImage(file=relative_to_assets("image_1.png"))
        canvas.create_image(960.0, 540.0, image=self.image_image_1)

        self.button_image_1 = PhotoImage(file=relative_to_assets("button_7.png"))
        Button(
            self.window,
            image=self.button_image_1,
            borderwidth=0,
            highlightthickness=0,
            command=self.main,
            relief="flat"
        ).place(x=1424.0, y=134.0, width=316.0, height=208.0)

        self.button_image_2 = PhotoImage(file=relative_to_assets("button_2.png"))
        Button(
            self.window,
            image=self.button_image_2,
            borderwidth=0,
            highlightthickness=0,
            command=lambda: print("button_2 clicked"),
            relief="flat"
        ).place(x=936.0, y=134.0, width=326.0, height=208.0)

        self.button_image_3 = PhotoImage(file=relative_to_assets("button_3.png"))
        Button(
            self.window,
            image=self.button_image_3,
            borderwidth=0,
            highlightthickness=0,
            command=lambda: teclado.run_keyb_thread(),
            relief="flat"
        ).place(x=936.0, y=458.0, width=326.0, height=194.0)

        self.button_image_4 = PhotoImage(file=relative_to_assets("button_4.png"))
        Button(
            self.window,
            image=self.button_image_4,
            borderwidth=0,
            highlightthickness=0,
            command=lambda: calculadora.run_calc_thread(),
            relief="flat"
        ).place(x=1424.0, y=458.0, width=326.0, height=194.0)

        self.button_image_5 = PhotoImage(file=relative_to_assets("button_5.png"))
        Button(
            self.window,
            image=self.button_image_5,
            borderwidth=0,
            highlightthickness=0,
            command=lambda: print("button_5 clicked"),
            relief="flat"
        ).place(x=1424.0, y=779.0, width=326.0, height=205.0)

        self.button_image_6 = PhotoImage(file=relative_to_assets("button_6.png"))
        Button(
            self.window,
            image=self.button_image_6,
            borderwidth=0,
            highlightthickness=0,
            command=lambda: print("button_6 clicked"),
            relief="flat"
        ).place(x=936.0, y=779.0, width=326.0, height=205.0)

    def openurl(self):
        webbrowser.open_new("https://google.com")

    def openyoutube(self):
        webbrowser.open_new("https://youtube.com")

    def opennetflix(self):
        webbrowser.open_new("https://netflix.com")

    def opentwitter(self):
        webbrowser.open_new("https://twitter.com")

    def closetabs_(self):
        time.sleep(3)
        pag.hotkey("ctrl", "w")


#Interface()
'''
import pyautogui as pag
pag.moveTo(1595, 345)
pag.moveTo(1110, 345)
pag.moveTo(1110, 665)
pag.moveTo(1595, 665)
Interface()
'''
