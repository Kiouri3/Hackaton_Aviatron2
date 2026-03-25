import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional
from abc import ABC, abstractmethod
from collections import deque
import random
import tkinter as tk
from tkinter import ttk, messagebox

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure


class ValveMode(Enum):
    NORMAL = "normal"
    JAMMED = "jammed"
    DRIVE_FAILURE = "drive_failure"


class ValveState(Enum):
    OPEN = "открыто"
    CLOSED = "закрыто"
    INTERMEDIATE = "промежуточное"


@dataclass
class PositionSensor:
    """Датчик положения."""
    noise: float = 0.2

    def read(self, actual_position: float) -> float:
        value = actual_position + random.uniform(-self.noise, self.noise)
        return max(0.0, min(100.0, round(value, 2)))


@dataclass
class TemperatureSensor:
    """Датчик температуры."""
    base_temp: float = 35.0
    ambient_temp: float = 25.0

    def read(self, moving: bool, mode: ValveMode) -> float:
        temp = self.base_temp

        if moving:
            temp += 8.0

        if mode == ValveMode.JAMMED:
            temp += 12.0
        elif mode == ValveMode.DRIVE_FAILURE:
            temp += 3.0

        temp += random.uniform(-0.5, 0.5)
        return round(temp, 2)


@dataclass
class CommandRecord:
    timestamp: str
    command_name: str
    details: str
    result: str


class CommandHistory:
    """История команд в стиле Command Pattern."""
    def __init__(self) -> None:
        self._records: List[CommandRecord] = []

    def add(self, record: CommandRecord) -> None:
        self._records.append(record)

    def all(self) -> List[CommandRecord]:
        return list(self._records)


class ValveEmulator:
    """
    Эмулятор задвижки НПС.
    Положение задается в процентах: 0 - закрыта, 100 - открыта.
    """

    def __init__(self, movement_speed_percent_per_sec: float = 20.0) -> None:
        self.position: float = 0.0
        self.target_position: float = 0.0
        self.movement_speed_percent_per_sec = movement_speed_percent_per_sec

        self.mode: ValveMode = ValveMode.NORMAL
        self.is_moving: bool = False

        self.position_sensor = PositionSensor()
        self.temperature_sensor = TemperatureSensor()

        self._lock = threading.Lock()
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_worker = False

        self.position_trace = deque(maxlen=300)  # (time, position)
        self.start_time = time.time()

        self._start_background_sampler()

    def _start_background_sampler(self) -> None:
        def sampler() -> None:
            while not self._stop_worker:
                with self._lock:
                    t = time.time() - self.start_time
                    self.position_trace.append((t, self.position))
                time.sleep(0.2)

        thread = threading.Thread(target=sampler, daemon=True)
        thread.start()

    def shutdown(self) -> None:
        self._stop_worker = True

    @property
    def state(self) -> ValveState:
        if self.position <= 0.01:
            return ValveState.CLOSED
        if self.position >= 99.99:
            return ValveState.OPEN
        return ValveState.INTERMEDIATE

    def set_mode(self, mode: ValveMode) -> None:
        with self._lock:
            self.mode = mode

    def get_position_sensor_value(self) -> float:
        with self._lock:
            return self.position_sensor.read(self.position)

    def get_temperature_sensor_value(self) -> float:
        with self._lock:
            return self.temperature_sensor.read(self.is_moving, self.mode)

    def get_status(self) -> dict:
        with self._lock:
            return {
                "position_actual": round(self.position, 2),
                "position_target": round(self.target_position, 2),
                "state": self.state.value,
                "mode": self.mode.value,
                "is_moving": self.is_moving,
                "position_sensor": self.position_sensor.read(self.position),
                "temperature_sensor": self.temperature_sensor.read(self.is_moving, self.mode),
            }

    def move_to(self, target_position: float) -> str:
        with self._lock:
            if self.mode == ValveMode.DRIVE_FAILURE:
                self.is_moving = False
                return "Отказ привода: движение невозможно"

            if self.mode == ValveMode.JAMMED:
                self.is_moving = False
                return "Заклинивание: задвижка не может изменить положение"

            target_position = max(0.0, min(100.0, target_position))
            self.target_position = target_position

            if self._worker_thread and self._worker_thread.is_alive():
                return "Задвижка уже выполняет перемещение"

            self._worker_thread = threading.Thread(
                target=self._movement_worker,
                args=(target_position,),
                daemon=True
            )
            self._worker_thread.start()
            return f"Запущено перемещение к {target_position:.1f}%"

    def _movement_worker(self, target_position: float) -> None:
        step_time = 0.1
        with self._lock:
            self.is_moving = True

        try:
            while True:
                with self._lock:
                    if self.mode == ValveMode.DRIVE_FAILURE:
                        self.is_moving = False
                        return

                    if self.mode == ValveMode.JAMMED:
                        self.is_moving = False
                        return

                    delta = target_position - self.position
                    if abs(delta) < 0.05:
                        self.position = target_position
                        self.is_moving = False
                        return

                    step = self.movement_speed_percent_per_sec * step_time
                    if delta > 0:
                        self.position = min(self.position + step, target_position)
                    else:
                        self.position = max(self.position - step, target_position)

                time.sleep(step_time)
        finally:
            with self._lock:
                self.is_moving = False


# =========================
# Command Pattern
# =========================
class ValveCommand(ABC):
    def __init__(self, valve: ValveEmulator, history: CommandHistory) -> None:
        self.valve = valve
        self.history = history

    @abstractmethod
    def execute(self) -> str:
        pass

    def _log(self, command_name: str, details: str, result: str) -> None:
        self.history.add(
            CommandRecord(
                timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
                command_name=command_name,
                details=details,
                result=result
            )
        )


class OpenCommand(ValveCommand):
    def execute(self) -> str:
        result = self.valve.move_to(100.0)
        self._log("OpenCommand", "Открыть на 100%", result)
        return result


class CloseCommand(ValveCommand):
    def execute(self) -> str:
        result = self.valve.move_to(0.0)
        self._log("CloseCommand", "Закрыть на 0%", result)
        return result


class SetPositionCommand(ValveCommand):
    def __init__(self, valve: ValveEmulator, history: CommandHistory, position: float) -> None:
        super().__init__(valve, history)
        self.position = position

    def execute(self) -> str:
        result = self.valve.move_to(self.position)
        self._log("SetPositionCommand", f"Установить {self.position:.1f}%", result)
        return result


class SetModeCommand(ValveCommand):
    def __init__(self, valve: ValveEmulator, history: CommandHistory, mode: ValveMode) -> None:
        super().__init__(valve, history)
        self.mode = mode

    def execute(self) -> str:
        self.valve.set_mode(self.mode)
        result = f"Режим установлен: {self.mode.value}"
        self._log("SetModeCommand", f"Переключение режима на {self.mode.value}", result)
        return result


class CommandInvoker:
    def execute_command(self, command: ValveCommand) -> str:
        return command.execute()


# =========================
# GUI
# =========================
class ValveApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Эмулятор задвижки НПС")

        self.valve = ValveEmulator(movement_speed_percent_per_sec=15.0)
        self.history = CommandHistory()
        self.invoker = CommandInvoker()

        self._build_ui()
        self._update_ui()

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=10)
        main.pack(fill=tk.BOTH, expand=True)

        left = ttk.Frame(main)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))

        right = ttk.Frame(main)
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        # Блок статуса
        status_frame = ttk.LabelFrame(left, text="Состояние задвижки", padding=10)
        status_frame.pack(fill=tk.X, pady=(0, 10))

        self.lbl_state = ttk.Label(status_frame, text="Состояние: -")
        self.lbl_state.pack(anchor="w")

        self.lbl_mode = ttk.Label(status_frame, text="Режим: -")
        self.lbl_mode.pack(anchor="w")

        self.lbl_position_actual = ttk.Label(status_frame, text="Фактическое положение: -")
        self.lbl_position_actual.pack(anchor="w")

        self.lbl_position_target = ttk.Label(status_frame, text="Целевое положение: -")
        self.lbl_position_target.pack(anchor="w")

        self.lbl_position_sensor = ttk.Label(status_frame, text="Датчик положения: -")
        self.lbl_position_sensor.pack(anchor="w")

        self.lbl_temp_sensor = ttk.Label(status_frame, text="Датчик температуры: -")
        self.lbl_temp_sensor.pack(anchor="w")

        self.lbl_moving = ttk.Label(status_frame, text="Движение: -")
        self.lbl_moving.pack(anchor="w")

        # Управление
        control_frame = ttk.LabelFrame(left, text="Управление", padding=10)
        control_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Button(
            control_frame, text="Открыть",
            command=self.open_valve
        ).pack(fill=tk.X, pady=2)

        ttk.Button(
            control_frame, text="Закрыть",
            command=self.close_valve
        ).pack(fill=tk.X, pady=2)

        partial_frame = ttk.Frame(control_frame)
        partial_frame.pack(fill=tk.X, pady=5)

        ttk.Label(partial_frame, text="Положение, %:").pack(side=tk.LEFT)
        self.position_entry = ttk.Entry(partial_frame, width=10)
        self.position_entry.insert(0, "50")
        self.position_entry.pack(side=tk.LEFT, padx=5)

        ttk.Button(
            control_frame, text="Установить положение",
            command=self.set_position
        ).pack(fill=tk.X, pady=2)

        # Режимы
        mode_frame = ttk.LabelFrame(left, text="Режим работы", padding=10)
        mode_frame.pack(fill=tk.X, pady=(0, 10))

        self.mode_var = tk.StringVar(value=ValveMode.NORMAL.value)
        for mode in ValveMode:
            ttk.Radiobutton(
                mode_frame,
                text=mode.value,
                value=mode.value,
                variable=self.mode_var,
                command=self.change_mode
            ).pack(anchor="w")

        # История команд
        history_frame = ttk.LabelFrame(left, text="История команд", padding=10)
        history_frame.pack(fill=tk.BOTH, expand=True)

        self.history_list = tk.Listbox(history_frame, width=70, height=18)
        self.history_list.pack(fill=tk.BOTH, expand=True)

        # График
        graph_frame = ttk.LabelFrame(right, text="График положения в реальном времени", padding=10)
        graph_frame.pack(fill=tk.BOTH, expand=True)

        self.figure = Figure(figsize=(8, 5), dpi=100)
        self.ax = self.figure.add_subplot(111)
        self.ax.set_xlabel("Время, сек")
        self.ax.set_ylabel("Положение, %")
        self.ax.set_ylim(-5, 105)
        self.ax.grid(True)

        self.line, = self.ax.plot([], [])

        self.canvas = FigureCanvasTkAgg(self.figure, master=graph_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    def open_valve(self) -> None:
        result = self.invoker.execute_command(OpenCommand(self.valve, self.history))
        self._append_last_history()
        self._notify(result)

    def close_valve(self) -> None:
        result = self.invoker.execute_command(CloseCommand(self.valve, self.history))
        self._append_last_history()
        self._notify(result)

    def set_position(self) -> None:
        try:
            position = float(self.position_entry.get().strip().replace(",", "."))
        except ValueError:
            messagebox.showerror("Ошибка", "Введите корректное число от 0 до 100")
            return

        if not 0 <= position <= 100:
            messagebox.showerror("Ошибка", "Положение должно быть в диапазоне 0..100")
            return

        result = self.invoker.execute_command(
            SetPositionCommand(self.valve, self.history, position)
        )
        self._append_last_history()
        self._notify(result)

    def change_mode(self) -> None:
        selected = self.mode_var.get()
        mode = ValveMode(selected)
        result = self.invoker.execute_command(
            SetModeCommand(self.valve, self.history, mode)
        )
        self._append_last_history()
        self._notify(result)

    def _append_last_history(self) -> None:
        last = self.history.all()[-1]
        text = f"{last.timestamp} | {last.command_name} | {last.details} | {last.result}"
        self.history_list.insert(tk.END, text)
        self.history_list.yview_moveto(1)

    def _notify(self, text: str) -> None:
        self.root.title(f"Эмулятор задвижки НПС — {text}")

    def _update_ui(self) -> None:
        status = self.valve.get_status()

        self.lbl_state.config(text=f"Состояние: {status['state']}")
        self.lbl_mode.config(text=f"Режим: {status['mode']}")
        self.lbl_position_actual.config(text=f"Фактическое положение: {status['position_actual']:.2f}%")
        self.lbl_position_target.config(text=f"Целевое положение: {status['position_target']:.2f}%")
        self.lbl_position_sensor.config(text=f"Датчик положения: {status['position_sensor']:.2f}%")
        self.lbl_temp_sensor.config(text=f"Датчик температуры: {status['temperature_sensor']:.2f} °C")
        self.lbl_moving.config(text=f"Движение: {'да' if status['is_moving'] else 'нет'}")

        self._update_plot()

        self.root.after(200, self._update_ui)

    def _update_plot(self) -> None:
        trace = list(self.valve.position_trace)
        if not trace:
            return

        xs = [item[0] for item in trace]
        ys = [item[1] for item in trace]

        self.line.set_data(xs, ys)

        xmin = max(0, xs[-1] - 60)
        xmax = max(60, xs[-1] + 1)
        self.ax.set_xlim(xmin, xmax)

        self.canvas.draw_idle()

    def on_close(self) -> None:
        self.valve.shutdown()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    app = ValveApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()


if __name__ == "__main__":
    main()