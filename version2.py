import sys
import json
import queue
import threading
from collections import deque
from datetime import datetime

import tkinter as tk
from tkinter import ttk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure


TEMP_MIN = 35.0
TEMP_MAX = 45.0
WINDOW_SIZE = 10
MAX_POINTS_ON_CHART = 100


class TemperatureMonitorApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Контроль температуры продукта")
        self.root.geometry("1100x700")
        self.root.minsize(900, 600)

        self.data_queue: queue.Queue = queue.Queue()
        self.temps = deque(maxlen=WINDOW_SIZE)

        self.timestamps = []
        self.raw_temps = []
        self.avg_temps = []

        self.total_count = 0

        self._build_ui()
        self._start_stdin_reader()
        self._schedule_ui_update()

    def _build_ui(self) -> None:
        self.root.configure(bg="#f4f6f8")

        main_frame = ttk.Frame(self.root, padding=12)
        main_frame.pack(fill=tk.BOTH, expand=True)

        header = ttk.Label(
            main_frame,
            text="Тестовое GUI-приложение контроля температуры нефти",
            font=("Arial", 16, "bold")
        )
        header.pack(anchor="w", pady=(0, 10))

        top_frame = ttk.Frame(main_frame)
        top_frame.pack(fill=tk.X, pady=(0, 10))

        left_panel = ttk.LabelFrame(top_frame, text="Текущее состояние", padding=10)
        left_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))

        right_panel = ttk.LabelFrame(top_frame, text="События и предупреждения", padding=10)
        right_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.label_last_ts = ttk.Label(left_panel, text="Время: —", font=("Arial", 11))
        self.label_last_ts.pack(anchor="w", pady=4)

        self.label_last_temp = ttk.Label(left_panel, text="Текущая температура: —", font=("Arial", 11))
        self.label_last_temp.pack(anchor="w", pady=4)

        self.label_avg_temp = ttk.Label(left_panel, text="Скользящее среднее (10): —", font=("Arial", 11))
        self.label_avg_temp.pack(anchor="w", pady=4)

        self.label_count = ttk.Label(left_panel, text="Обработано сообщений: 0", font=("Arial", 11))
        self.label_count.pack(anchor="w", pady=4)

        self.raw_status_var = tk.StringVar(value="RAW status: OK")
        self.avg_status_var = tk.StringVar(value="AVG status: OK")

        self.raw_status_label = tk.Label(
            left_panel,
            textvariable=self.raw_status_var,
            font=("Arial", 11, "bold"),
            bg="#dff0d8",
            fg="#256029",
            relief=tk.GROOVE,
            padx=8,
            pady=6
        )
        self.raw_status_label.pack(fill=tk.X, pady=(10, 6))

        self.avg_status_label = tk.Label(
            left_panel,
            textvariable=self.avg_status_var,
            font=("Arial", 11, "bold"),
            bg="#dff0d8",
            fg="#256029",
            relief=tk.GROOVE,
            padx=8,
            pady=6
        )
        self.avg_status_label.pack(fill=tk.X)

        self.log_text = tk.Text(
            right_panel,
            height=12,
            wrap="word",
            font=("Consolas", 10),
            state=tk.DISABLED
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

        chart_frame = ttk.LabelFrame(main_frame, text="График скользящего среднего", padding=10)
        chart_frame.pack(fill=tk.BOTH, expand=True)

        self.figure = Figure(figsize=(10, 5), dpi=100)
        self.ax = self.figure.add_subplot(111)
        self.ax.set_title("Средняя температура по последним 10 измерениям")
        self.ax.set_xlabel("Время")
        self.ax.set_ylabel("Температура, °C")
        self.ax.grid(True)

        self.avg_line, = self.ax.plot([], [], label="Avg(10)")
        self.ax.axhline(TEMP_MIN, linestyle="--", linewidth=1)
        self.ax.axhline(TEMP_MAX, linestyle="--", linewidth=1)
        self.ax.legend()

        self.canvas = FigureCanvasTkAgg(self.figure, master=chart_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    def _start_stdin_reader(self) -> None:
        thread = threading.Thread(target=self._stdin_reader, daemon=True)
        thread.start()

    def _stdin_reader(self) -> None:
        for line in sys.stdin:
            cleaned = line.strip()
            if not cleaned:
                continue
            self.data_queue.put(cleaned)

    def _schedule_ui_update(self) -> None:
        self._process_incoming_data()
        self.root.after(200, self._schedule_ui_update)

    def _process_incoming_data(self) -> None:
        while not self.data_queue.empty():
            line = self.data_queue.get()
            self._handle_line(line)

    def _handle_line(self, line: str) -> None:
        try:
            data = json.loads(line)

            ts = data["ts"]
            temp = float(data["temp"])

            self.temps.append(temp)
            avg_temp = sum(self.temps) / len(self.temps)

            self.total_count += 1

            self.timestamps.append(ts)
            self.raw_temps.append(temp)
            self.avg_temps.append(avg_temp)

            if len(self.timestamps) > MAX_POINTS_ON_CHART:
                self.timestamps.pop(0)
                self.raw_temps.pop(0)
                self.avg_temps.pop(0)

            raw_alert = not (TEMP_MIN <= temp <= TEMP_MAX)
            avg_alert = not (TEMP_MIN <= avg_temp <= TEMP_MAX)

            self._update_status_labels(ts, temp, avg_temp, raw_alert, avg_alert)
            self._append_log(ts, temp, avg_temp, raw_alert, avg_alert)
            self._refresh_chart()

        except json.JSONDecodeError:
            self._append_system_log(f"Некорректный JSON: {line}")
        except KeyError:
            self._append_system_log(f"Отсутствуют обязательные поля ts/temp: {line}")
        except ValueError:
            self._append_system_log(f"Некорректное значение температуры: {line}")
        except Exception as exc:
            self._append_system_log(f"Ошибка обработки: {exc}")

    def _update_status_labels(
        self,
        ts: str,
        temp: float,
        avg_temp: float,
        raw_alert: bool,
        avg_alert: bool
    ) -> None:
        self.label_last_ts.config(text=f"Время: {ts}")
        self.label_last_temp.config(text=f"Текущая температура: {temp:.2f} °C")
        self.label_avg_temp.config(text=f"Скользящее среднее (10): {avg_temp:.2f} °C")
        self.label_count.config(text=f"Обработано сообщений: {self.total_count}")

        if raw_alert:
            self.raw_status_var.set(f"RAW status: ALERT_RAW (temp={temp:.2f} °C)")
            self.raw_status_label.config(bg="#f8d7da", fg="#842029")
        else:
            self.raw_status_var.set(f"RAW status: OK (temp={temp:.2f} °C)")
            self.raw_status_label.config(bg="#dff0d8", fg="#256029")

        if avg_alert:
            self.avg_status_var.set(f"AVG status: ALERT_AVG (avg={avg_temp:.2f} °C)")
            self.avg_status_label.config(bg="#fff3cd", fg="#664d03")
        else:
            self.avg_status_var.set(f"AVG status: OK (avg={avg_temp:.2f} °C)")
            self.avg_status_label.config(bg="#dff0d8", fg="#256029")

    def _append_log(
        self,
        ts: str,
        temp: float,
        avg_temp: float,
        raw_alert: bool,
        avg_alert: bool
    ) -> None:
        messages = []
        if raw_alert:
            messages.append("ALERT_RAW: полученная температура вне диапазона")
        if avg_alert:
            messages.append("ALERT_AVG: скользящее среднее вне диапазона")
        if not messages:
            messages.append("OK")

        log_line = (
            f"{ts} | temp={temp:.2f} °C | avg10={avg_temp:.2f} °C | "
            f"{' ; '.join(messages)}"
        )
        self._append_system_log(log_line)

    def _append_system_log(self, message: str) -> None:
        now_str = datetime.now().strftime("%H:%M:%S")

        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"[{now_str}] {message}\n")
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    def _refresh_chart(self) -> None:
        x_values = list(range(len(self.avg_temps)))

        self.avg_line.set_data(x_values, self.avg_temps)

        self.ax.set_xlim(0, max(len(x_values) - 1, 10))

        if self.avg_temps:
            min_y = min(min(self.avg_temps), TEMP_MIN) - 2
            max_y = max(max(self.avg_temps), TEMP_MAX) + 2
            if min_y == max_y:
                min_y -= 1
                max_y += 1
            self.ax.set_ylim(min_y, max_y)

        step = max(1, len(self.timestamps) // 8)
        tick_positions = list(range(0, len(self.timestamps), step))
        tick_labels = [self._short_ts(self.timestamps[i]) for i in tick_positions]

        self.ax.set_xticks(tick_positions)
        self.ax.set_xticklabels(tick_labels, rotation=30, ha="right")

        self.canvas.draw()

    @staticmethod
    def _short_ts(ts: str) -> str:
        try:
            if "T" in ts:
                return ts.split("T")[1][:8]
            return ts[-8:]
        except Exception:
            return ts


def main() -> None:
    root = tk.Tk()
    app = TemperatureMonitorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()