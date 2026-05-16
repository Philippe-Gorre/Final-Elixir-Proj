# ─────────────────────────────────────────────────────────────────────────────
#  Elixir Clinical Manager  –  app.py  (Session Tracking System)
# ─────────────────────────────────────────────────────────────────────────────

from PySide6.QtWidgets import (
    QPushButton, QApplication, QMainWindow, QWidget, QMessageBox,
    QTableWidgetItem, QFrame, QHBoxLayout, QVBoxLayout, QLabel,
    QSizePolicy, QScrollArea, QAbstractItemView, QGridLayout, QLineEdit,
)
from PySide6.QtUiTools import QUiLoader
from PySide6.QtCore import (
    QFile, QIODevice, QTimer, QDateTime, QDate, Qt, QRegularExpression,
    QStringListModel, QObject, QEvent,
)
from PySide6.QtGui import QFont, QRegularExpressionValidator
import sys
import os
import psycopg2

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def ui_path(filename: str) -> str:
    return os.path.join(BASE_DIR, filename)


def load_ui(path: str, parent=None):
    """Load a Qt Designer .ui file; raise RuntimeError on failure."""
    file = QFile(path)
    if not file.open(QIODevice.OpenModeFlag.ReadOnly):
        raise RuntimeError(f"Cannot open UI file: {path}")
    widget = QUiLoader().load(file, parent)
    file.close()
    if widget is None:
        raise RuntimeError(f"QUiLoader failed to load: {path}")
    return widget


# ─────────────────────────────────────────────────────────────────────────────
#  CARD WIDGETS
# ─────────────────────────────────────────────────────────────────────────────

class AppointmentCard(QFrame):
    """Single appointment row rendered as a card."""

    STATUS_STYLES = {
        "Completed": "color:#16a34a; background:#dcfce7; border:1px solid #bbf7d0;",
        "Scheduled": "color:#1d4ed8; background:#dbeafe; border:1px solid #bfdbfe;",
        "Overdue":   "color:#dc2626; background:#fee2e2; border:1px solid #fecaca;",
    }

    def __init__(self, patient_name, service, doctor,
                 status="Scheduled", on_reschedule=None, on_complete=None,
                 show_complete_btn=True, date_label=None, appt_date=None,
                 balance=None, sessions_used=0, total_sessions=1, parent=None):
        super().__init__(parent)
        self._status        = status
        self._patient_name  = patient_name
        self._service       = service
        self._doctor        = doctor
        self._balance       = balance
        self._on_complete       = on_complete
        self._show_complete_btn = show_complete_btn
        self._date_label        = date_label
        self._appt_date         = appt_date
        self._sessions_used     = sessions_used
        self._total_sessions    = total_sessions
        self._search_text       = f"{patient_name} {service} {doctor} {status}".lower()

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet("""
            AppointmentCard {
                background: white;
                border: 1px solid #e5e7eb;
                border-radius: 10px;
            }
            AppointmentCard:hover {
                border: 1px solid #d1d5db;
                background: #f9fafb;
            }
        """)
        self.setMinimumHeight(100)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(0)

        # ── Left: name / service / meta ──────────────────────────
        left = QVBoxLayout()
        left.setSpacing(4)

        name_lbl = QLabel(patient_name)
        f = QFont(); f.setPointSize(11); f.setBold(True)
        name_lbl.setFont(f)
        name_lbl.setStyleSheet("color:#111827; border:none; background:transparent;")

        svc_lbl = QLabel(service)
        svc_lbl.setStyleSheet("color:#6b7280; font-size:13px; border:none; background:transparent;")

        meta = QHBoxLayout(); meta.setSpacing(20)
        self._meta_layout = meta
        balance_str = f"₱{balance:,.2f}" if isinstance(balance, (int, float)) else (balance or "—")

        display_date = appt_date or date_label or "Constant"
        meta_items = [(display_date, "📅"), (doctor, "👤")]

        for text, icon in meta_items:
            lbl = QLabel(f"{icon}  {text}")
            lbl.setStyleSheet("color:#374151; font-size:12px; border:none; background:transparent;")
            meta.addWidget(lbl)

        # Balance label
        self._balance_lbl = QLabel(f"💰  {balance_str}")
        self._balance_lbl.setStyleSheet(
            "color:#374151; font-size:12px; border:none; background:transparent;"
        )
        meta.addWidget(self._balance_lbl)

        # ── Session progress label ──
        ts = int(total_sessions) if total_sessions else 1
        self._session_lbl = QLabel(f"🔄  Session {sessions_used}/{ts}")
        self._session_lbl.setStyleSheet(
            "color:#7c3aed; font-size:12px; font-weight:bold; border:none; background:transparent;"
        )
        meta.addWidget(self._session_lbl)
        meta.addStretch()

        left.addWidget(name_lbl)
        left.addWidget(svc_lbl)
        left.addSpacing(6)
        left.addLayout(meta)

        # ── Right: badge + Complete button ────────────────────────
        right = QVBoxLayout()
        right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        right.setSpacing(8)

        self._badge = QLabel(status)
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge_style = self.STATUS_STYLES.get(status, self.STATUS_STYLES["Scheduled"])
        self._badge.setStyleSheet(
            f"{badge_style} border-radius:12px; padding:4px 14px; font-size:12px;"
        )
        self._badge.setFixedHeight(28)
        self._badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self._complete_btn = QPushButton("Complete ✓")
        self._complete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._complete_btn.setStyleSheet("""
            QPushButton {
                background:transparent; color:#16a34a;
                border:1px solid #bbf7d0; border-radius:6px;
                padding:4px 12px; font-size:11px; font-weight:bold;
            }
            QPushButton:hover { background:#f0fdf4; border:1px solid #86efac; }
        """)
        self._complete_btn.clicked.connect(self._mark_complete)
        if status == "Completed" or not self._show_complete_btn:
            self._complete_btn.hide()

        right.addWidget(self._badge, alignment=Qt.AlignmentFlag.AlignRight)
        right.addWidget(self._complete_btn, alignment=Qt.AlignmentFlag.AlignRight)

        outer.addLayout(left, stretch=1)
        outer.addLayout(right)

    def _mark_complete(self):
        self._complete_btn.setEnabled(False)
        self._complete_btn.setText("Pending payment…")
        if self._on_complete:
            self._on_complete(
                self._patient_name, self._service, self._doctor,
                on_paid=self.confirm_complete,
                on_cancelled=self._cancel_complete,
            )

    def confirm_complete(self):
        self._status = "Completed"
        self._search_text = self._search_text.replace(
            "scheduled", "completed").replace("overdue", "completed")
        style = self.STATUS_STYLES["Completed"]
        self._badge.setText("Completed")
        self._badge.setStyleSheet(
            f"{style} border-radius:12px; padding:4px 14px; font-size:12px;"
        )
        self._complete_btn.hide()

    def update_balance(self, remaining: float):
        self._balance = remaining
        if remaining <= 0:
            self._balance_lbl.setText("✅  Paid")
            self._balance_lbl.setStyleSheet(
                "color:#16a34a; font-size:12px; font-weight:bold; border:none; background:transparent;"
            )
        else:
            self._balance_lbl.setText(f"💰  ₱{remaining:,.2f}")
            self._balance_lbl.setStyleSheet(
                "color:#dc2626; font-size:12px; font-weight:bold; border:none; background:transparent;"
            )

    def update_sessions(self, sessions_used: int, total_sessions: int):
        """Refresh the session counter label."""
        self._sessions_used  = sessions_used
        self._total_sessions = total_sessions
        ts = int(total_sessions) if total_sessions else 1
        self._session_lbl.setText(f"🔄  Session {sessions_used}/{ts}")
        if sessions_used >= ts:
            self._session_lbl.setStyleSheet(
                "color:#16a34a; font-size:12px; font-weight:bold; border:none; background:transparent;"
            )
        else:
            self._session_lbl.setStyleSheet(
                "color:#7c3aed; font-size:12px; font-weight:bold; border:none; background:transparent;"
            )

    def update_info(self, date_label: str, balance: float):
        self._date_label = date_label
        for i in range(self._meta_layout.count()):
            item = self._meta_layout.itemAt(i)
            if item and item.widget():
                lbl = item.widget()
                if isinstance(lbl, QLabel) and lbl.text().startswith("📅"):
                    lbl.setText(f"📅  {date_label}")
                    break
        self.update_balance(balance)

    def _cancel_complete(self):
        self._complete_btn.setEnabled(True)
        self._complete_btn.setText("Complete ✓")

    def matches(self, text: str) -> bool:
        return not text or text.lower() in self._search_text


class AppointmentsListWidget(QWidget):
    """Scrollable vertical list of AppointmentCards with built-in search."""

    def __init__(self, show_complete_btn=True, today_only=False, parent=None):
        super().__init__(parent)
        self._show_complete_btn = show_complete_btn
        self._today_only        = today_only
        self._cards: list[AppointmentCard] = []

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(8)

        self._search_bar = QLineEdit()
        self._search_bar.setPlaceholderText("🔍  Search by name, service, doctor, or status...")
        self._search_bar.setFixedHeight(38)
        self._search_bar.setStyleSheet("""
            QLineEdit {
                background:#f9fafb;
                border:1px solid #d1d5db;
                border-radius:8px;
                padding:4px 14px;
                font-size:13px;
                color:#111827;
            }
            QLineEdit:focus { border:1.5px solid #6b7280; }
        """)
        self._search_bar.textChanged.connect(self._filter)
        main_layout.addWidget(self._search_bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("background:transparent;")

        self.container = QWidget()
        self.container.setStyleSheet("background:transparent;")
        self.cards_layout = QVBoxLayout(self.container)
        self.cards_layout.setContentsMargins(10, 10, 10, 10)
        self.cards_layout.setSpacing(12)
        self.cards_layout.addStretch()

        self.scroll.setWidget(self.container)
        main_layout.addWidget(self.scroll)

    def _filter(self, text: str):
        for card in self._cards:
            card.setVisible(card.matches(text))

    def add_card(self, patient_name, service, doctor,
                 status="Scheduled", on_reschedule=None, on_complete=None,
                 date_label=None, appt_date=None, balance=None,
                 sessions_used=0, total_sessions=1):
        if self._today_only and status != "Overdue":
            today_str = QDate.currentDate().toString("MMMM d, yyyy")
            target_date = appt_date or date_label
            if target_date != today_str:
                return

        card = AppointmentCard(patient_name, service, doctor,
                               status, on_reschedule, on_complete,
                               show_complete_btn=self._show_complete_btn,
                               date_label=date_label,
                               appt_date=appt_date,
                               balance=balance,
                               sessions_used=sessions_used,
                               total_sessions=total_sessions)
        self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)
        self._cards.append(card)

    def update_or_add_card(self, patient_name, service, doctor,
                            status="Scheduled", on_complete=None,
                            date_label=None, appt_date=None, balance=None,
                            sessions_used=0, total_sessions=1):
        target_date = date_label or appt_date or ""
        for card in self._cards:
            card_date = card._date_label or card._appt_date or ""
            if (card._patient_name == patient_name
                    and card._service == service
                    and card_date == target_date):
                card.update_info(target_date, balance or 0.0)
                card.update_sessions(sessions_used, total_sessions)
                return
        self.add_card(patient_name, service, doctor,
                      status=status, on_complete=on_complete,
                      date_label=date_label, appt_date=appt_date, balance=balance,
                      sessions_used=sessions_used, total_sessions=total_sessions)

    def clear_cards(self):
        self._cards.clear()
        while self.cards_layout.count() > 1:
            item = self.cards_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def card_count(self) -> int:
        return self.cards_layout.count() - 1


# ── Revenue Card ────────────────────────────────────────────────────────────

class RevenueCard(QFrame):
    STATUS_STYLES = {
        "Paid":    "color:#16a34a; background:#dcfce7; border:1px solid #bbf7d0;",
        "Partial": "color:#7c3aed; background:#ede9fe; border:1px solid #ddd6fe;",
        "Pending": "color:#b45309; background:#fef9c3; border:1px solid #fde68a;",
        "Overdue": "color:#dc2626; background:#fee2e2; border:1px solid #fecaca;",
    }

    def __init__(self, invoice_no, patient, service, amount,
                 status="Pending", parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet("""
            RevenueCard {
                background:white;
                border:1px solid #e5e7eb;
                border-radius:10px;
            }
            RevenueCard:hover {
                border:1px solid #d1d5db;
                background:#f9fafb;
            }
        """)
        self.setMinimumHeight(80)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(20, 14, 20, 14)

        left = QVBoxLayout(); left.setSpacing(4)
        inv_lbl = QLabel(f"Invoice #{invoice_no}  ·  {patient}")
        f = QFont(); f.setPointSize(11); f.setBold(True)
        inv_lbl.setFont(f)
        inv_lbl.setStyleSheet("color:#111827; border:none; background:transparent;")

        svc_lbl = QLabel(service)
        svc_lbl.setStyleSheet("color:#6b7280; font-size:12px; border:none; background:transparent;")

        left.addWidget(inv_lbl)
        left.addWidget(svc_lbl)

        right = QVBoxLayout()
        right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        right.setSpacing(6)

        amt_lbl = QLabel(f"₱{amount:,.2f}" if isinstance(amount, (int, float)) else f"₱{amount}")
        f2 = QFont(); f2.setPointSize(13); f2.setBold(True)
        amt_lbl.setFont(f2)
        amt_lbl.setStyleSheet("color:#111827; border:none; background:transparent;")

        badge = QLabel(status)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge_style = self.STATUS_STYLES.get(status, self.STATUS_STYLES["Pending"])
        badge.setStyleSheet(f"{badge_style} border-radius:10px; padding:3px 12px; font-size:11px;")
        badge.setFixedHeight(24)
        badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        right.addWidget(amt_lbl, alignment=Qt.AlignmentFlag.AlignRight)
        right.addWidget(badge,   alignment=Qt.AlignmentFlag.AlignRight)

        outer.addLayout(left, stretch=1)
        outer.addLayout(right)


class RevenueListWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("background:transparent;")

        self.container = QWidget()
        self.container.setStyleSheet("background:transparent;")
        self.cards_layout = QVBoxLayout(self.container)
        self.cards_layout.setContentsMargins(10, 10, 10, 10)
        self.cards_layout.setSpacing(10)
        self.cards_layout.addStretch()

        self.scroll.setWidget(self.container)
        layout.addWidget(self.scroll)

        self._cards: list[tuple[RevenueCard, str, str, str]] = []

    def add_card(self, invoice_no, patient, service, amount, status="Pending"):
        card = RevenueCard(invoice_no, patient, service, amount, status)
        self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)
        self._cards.append((card, patient.lower(), service.lower(), str(invoice_no).lower()))

    def search(self, text: str):
        t = text.lower()
        for card, patient, service, inv in self._cards:
            card.setVisible(not t or t in patient or t in service or t in inv)

    def clear_cards(self):
        self._cards.clear()
        while self.cards_layout.count() > 1:
            item = self.cards_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()


# ── Service / Package Card ───────────────────────────────────────────────────

class ServicePackageCard(QFrame):
    def __init__(self, name, services: list[str], sessions, price, parent=None):
        super().__init__(parent)
        self.setFixedSize(260, 280)
        self.setStyleSheet("""
            ServicePackageCard {
                background-color: #d1d5db;
                border-radius: 20px;
                border: none;
            }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 24, 20, 24)

        name_lbl = QLabel(name)
        name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name_lbl.setStyleSheet("font-size:15px; font-weight:bold; color:black; background:transparent;")

        svc_layout = QVBoxLayout(); svc_layout.setSpacing(4)
        for s in services:
            lbl = QLabel(s)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("font-size:12px; color:#374151; background:transparent;")
            svc_layout.addWidget(lbl)

        sessions_lbl = QLabel(f"🔄 Total Sessions: {int(float(sessions))}")
        sessions_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sessions_lbl.setStyleSheet("font-size:11px; font-weight:bold; color:#4b5563; background:transparent;")

        price_lbl = QLabel(price)
        price_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        price_lbl.setStyleSheet("font-size:14px; font-weight:600; color:black; background:transparent;")

        layout.addWidget(name_lbl)
        layout.addStretch()
        layout.addLayout(svc_layout)
        layout.addSpacing(8)
        layout.addWidget(sessions_lbl)
        layout.addStretch()
        layout.addWidget(price_lbl)


class ServicesGridWidget(QWidget):
    columns = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        main = QVBoxLayout(self)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("background:transparent;")

        self.container = QWidget()
        self.container.setStyleSheet("background:transparent;")
        self.grid = QGridLayout(self.container)
        self.grid.setSpacing(16)
        self.grid.setContentsMargins(10, 10, 10, 10)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        self.scroll.setWidget(self.container)
        main.addWidget(self.scroll)

    def add_package(self, name, services: list[str], sessions, price):
        count = self.grid.count()
        row, col = divmod(count, self.columns)
        card = ServicePackageCard(name, services, sessions, price)
        self.grid.addWidget(card, row, col)

    def clear_packages(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()


# ─────────────────────────────────────────────────────────────────────────────
#  SECONDARY WINDOWS
# ─────────────────────────────────────────────────────────────────────────────

class LoginWindow:
    def __init__(self):
        self.ui = load_ui(ui_path("logintab.ui"))
        self.ui.login_button.clicked.connect(self.login)
        self.ui.cancel_button.clicked.connect(self.cancel)
        self.ui.user_line.setPlaceholderText("Enter username")
        self.ui.pass_line.setPlaceholderText("Enter password")

    def login(self):
        if (self.ui.user_line.text() == "admin"
                and self.ui.pass_line.text() == "admin123"):
            self.ui.close()
            self.main_window = ElixirApp()
            self.main_window.showMaximized()
        else:
            QMessageBox.warning(self.ui, "Login Failed",
                                "Invalid username or password!")
            self.ui.pass_line.clear()

    def cancel(self):
        self.ui.close()
        sys.exit()

    def show(self):
        self.ui.show()


class AppointmentWindow:
    PLACEHOLDER = "-- Select Service/Package --"

    def __init__(self, on_booked_callback=None, services: dict | None = None):
        self.on_booked_callback = on_booked_callback
        self._services = services or {}
        self.ui = load_ui(ui_path("appointment_tab.ui"))
        self.ui.setWindowTitle("New Appointment")

        self._populate_services_combo()
        self.ui.pat_name.setPlaceholderText("First Name")
        self.ui.pat_lname.setPlaceholderText("Last Name")
        self.ui.pat_address.setPlaceholderText("Address")
        self.ui.pat_email.setPlaceholderText("email@example.com")
        self.ui.pat_phone.setPlaceholderText("09xxxxxxxxx")

        self.ui.services_label.currentIndexChanged.connect(self._on_service_selected)
        self._on_service_selected(self.ui.services_label.currentIndex())

        alpha_v = QRegularExpressionValidator(QRegularExpression(r"^[a-zA-Z\s]*$"))
        self.ui.pat_name.setValidator(alpha_v)
        self.ui.pat_lname.setValidator(alpha_v)
        self.ui.pat_phone.setValidator(
            QRegularExpressionValidator(QRegularExpression(r"^\d*$"))
        )
        self.ui.pat_email.setValidator(
            QRegularExpressionValidator(
                QRegularExpression(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
            )
        )

        self.ui.appoint_button.clicked.connect(self.book_appointment)

        # Session check callback — set by ElixirApp after construction
        self._session_check_callback = None

    def set_session_check_callback(self, cb):
        """Inject a callback(patient_name, service) -> bool that returns True if sessions are exhausted."""
        self._session_check_callback = cb

    def book_appointment(self):
        first   = self.ui.pat_name.text().strip()
        last    = self.ui.pat_lname.text().strip()
        email   = self.ui.pat_email.text().strip()
        phone   = self.ui.pat_phone.text().strip()
        service = self.ui.services_label.currentText()

        if not first or not last:
            QMessageBox.warning(self.ui, "Missing Field",
                                "Please enter both First and Last name.")
            return
        if not self.ui.pat_email.hasAcceptableInput():
            QMessageBox.warning(self.ui, "Invalid Email",
                                "Please enter a valid email address.")
            return
        if len(phone) < 10:
            QMessageBox.warning(self.ui, "Invalid Phone",
                                "Please enter a valid 10–11 digit phone number.")
            return
        if service == self.PLACEHOLDER:
            QMessageBox.warning(self.ui, "Missing Field",
                                "Please select a service.")
            return

        full_name = f"{first} {last}"

        # ── Session exhaustion guard ──────────────────────────────
        if self._session_check_callback and self._session_check_callback(full_name, service):
            QMessageBox.warning(
                self.ui, "Sessions Exhausted",
                f"⚠️  {full_name} has already completed all sessions for:\n"
                f'"{service}"\n\n'
                "No further bookings are allowed for this package.\n"
                "Please select a different service or package."
            )
            return

        today = QDate.currentDate().toString("MMMM d, yyyy")
        data = {
            "first_name": first, "last_name": last, "name": full_name,
            "email": email, "phone": phone,
            "service": service,
            "date": today,
        }
        if self.on_booked_callback:
            self.on_booked_callback(data)

        QMessageBox.information(
            self.ui, "Appointment Booked",
            f"Appointment for {data['name']}\nDate: {today}\nService: {service}"
        )
        self.ui.close()

    def _populate_services_combo(self):
        self.ui.services_label.blockSignals(True)
        self.ui.services_label.clear()
        self.ui.services_label.addItem(self.PLACEHOLDER)
        for name in self._services:
            self.ui.services_label.addItem(name)
        self.ui.services_label.blockSignals(False)

    def add_service_to_combo(self, name: str, price: float):
        self._services[name] = price
        if self.ui.services_label.findText(name) == -1:
            self.ui.services_label.addItem(name)

    def _on_service_selected(self, index: int):
        name = self.ui.services_label.currentText()
        if name == self.PLACEHOLDER or name == "":
            self.ui.serv_name.setText("")
            self.ui.serv_fee.setText("")
            self.ui.serv_total_fee.setText("")
        else:
            price = self._services.get(name, 0.0)
            price_str = f"₱{price:,.2f}"
            self.ui.serv_name.setText(name)
            self.ui.serv_fee.setText(price_str)
            self.ui.serv_total_fee.setText(price_str)

    def reset_form(self):
        for field in (self.ui.pat_name, self.ui.pat_lname, self.ui.pat_address,
                      self.ui.pat_email, self.ui.pat_phone):
            field.clear()
        self.ui.services_label.setCurrentIndex(0)

    def show(self):
        self.ui.show(); self.ui.raise_(); self.ui.activateWindow()

    def isVisible(self):
        return self.ui.isVisible()


class PaymentWindow(QObject):
    PAYMENT_MODES = [
        "-- Select Mode of Payment --",
        "Cash", "GCash", "Credit Card", "Debit Card",
    ]

    def __init__(self, on_paid_callback=None, on_cancelled_callback=None,
                 patient_store: dict | None = None,
                 prefill_name: str = "", prefill_amount: float = 0.0,
                 prefill_service: str = ""):
        super().__init__()
        self.on_paid_callback      = on_paid_callback
        self.on_cancelled_callback = on_cancelled_callback
        self.patient_store         = patient_store or {}
        self._prefill_service      = prefill_service if prefill_name else ""
        self._paid                 = False

        self.ui = load_ui(ui_path("payment_tab.ui"))
        self.ui.setWindowTitle("Payment")
        self.ui.installEventFilter(self)

        self.ui.mop_label.addItems(self.PAYMENT_MODES)

        if prefill_name:
            self.ui.pat_fullname.setText(prefill_name)
            self.ui.pat_fullname.setReadOnly(True)
            self.ui.pat_fullname.setStyleSheet(
                "background:#f1f5f9; color:#64748b; border:1.5px solid #e2e8f0;"
                "border-radius:10px; padding:0 14px; font-size:14px;"
            )
        self.ui.pat_fullname.textChanged.connect(self._on_name_changed)

        if prefill_amount > 0:
            self.ui.amount_input.setText(f"{prefill_amount:.2f}")
        self.ui.amount_input.textChanged.connect(self._on_amount_changed)

        self.ui.pay_button.clicked.connect(self.process_payment)

        self._list_model = QStringListModel()
        self.ui.listView.setModel(self._list_model)

        if prefill_name:
            self._refresh_balance_display(prefill_name, prefill_service)
            self._populate_list(prefill_name)
            self._on_amount_changed(self.ui.amount_input.text())

    def eventFilter(self, obj, event):
        if obj == self.ui and event.type() == QEvent.Type.Close:
            if not self._paid and self.on_cancelled_callback:
                self.on_cancelled_callback()
        return super().eventFilter(obj, event)

    def _on_name_changed(self, name: str):
        self._populate_list(name)
        self._refresh_balance_display(name.strip(), self._prefill_service)

    def _on_amount_changed(self, text: str):
        try:
            self.ui.payment_amount.setText(f"₱ {float(text):,.2f}")
        except ValueError:
            self.ui.payment_amount.setText("₱ 0.00")

    def _refresh_balance_display(self, name: str, service: str = "") -> float:
        rec      = self.patient_store.get(name, {})
        balances = rec.get("balances", {})

        if service and service in balances:
            b           = balances[service]
            total_due   = b["total_due"]
            amount_paid = b["amount_paid"]
        elif balances:
            total_due   = sum(b["total_due"]   for b in balances.values())
            amount_paid = sum(b["amount_paid"] for b in balances.values())
        else:
            total_due   = 0.0
            amount_paid = 0.0

        remaining = max(total_due - amount_paid, 0.0)

        self.ui.lbl_total_due.setText(f"₱ {total_due:,.2f}")
        self.ui.lbl_amount_paid.setText(f"₱ {amount_paid:,.2f}")

        if remaining <= 0 and total_due > 0:
            self.ui.lbl_remaining.setStyleSheet("font-size:13px; font-weight:800; color:#16a34a;")
            self.ui.lbl_remaining.setText("₱ 0.00  ✓ Fully Paid")
        elif total_due == 0:
            self.ui.lbl_remaining.setStyleSheet("font-size:13px; font-weight:800; color:#94a3b8;")
            self.ui.lbl_remaining.setText("—")
        else:
            self.ui.lbl_remaining.setStyleSheet("font-size:13px; font-weight:800; color:#dc2626;")
            self.ui.lbl_remaining.setText(f"₱ {remaining:,.2f}")

        return remaining

    def _populate_list(self, name: str):
        name = name.strip()
        rec  = self.patient_store.get(name)
        if rec and rec.get("appointments"):
            lines = [
                f"• {a['date']}  |  {a['service']}  [{a['status']}]"
                for a in rec["appointments"]
            ]
        else:
            lines = ["No appointment records found for this patient."]
        self._list_model.setStringList(lines)

    def process_payment(self):
        name = self.ui.pat_fullname.text().strip()
        mop  = self.ui.mop_label.currentText()
        try:
            amount = float(self.ui.amount_input.text().strip() or 0)
        except ValueError:
            amount = 0.0

        if not name or mop == self.PAYMENT_MODES[0] or amount <= 0:
            QMessageBox.warning(self.ui, "Missing/Invalid Field",
                                "Please review payment fields configuration data entries.")
            return

        rec      = self.patient_store.get(name, {})
        balances = rec.get("balances", {})
        svc      = self._prefill_service

        if svc and svc in balances:
            remaining = max(balances[svc]["total_due"] - balances[svc]["amount_paid"], 0.0)
        elif balances:
            remaining = max(
                sum(b["total_due"] for b in balances.values()) -
                sum(b["amount_paid"] for b in balances.values()), 0.0
            )
        else:
            remaining = float("inf")

        if remaining == 0.0 and balances:
            QMessageBox.information(self.ui, "Fully Paid",
                                    f"{name}'s balance is already fully settled.")
            return

        if remaining != float("inf") and amount > remaining + 0.005:
            QMessageBox.warning(self.ui, "Exceeds Balance",
                                f"₱{amount:,.2f} exceeds the remaining balance of ₱{remaining:,.2f}.")
            return

        if svc and svc in balances:
            new_paid   = balances[svc]["amount_paid"] + amount
            fully_paid = new_paid >= balances[svc]["total_due"] - 0.005
        elif balances:
            total_paid_after = sum(b["amount_paid"] for b in balances.values()) + amount
            fully_paid = total_paid_after >= sum(b["total_due"] for b in balances.values()) - 0.005
        else:
            fully_paid = True

        apts    = rec.get("appointments", [])
        service = svc or (apts[-1]["service"] if apts else "General Payment")

        if self.on_paid_callback:
            self.on_paid_callback({
                "name":       name,
                "mop":        mop,
                "amount":     amount,
                "service":    service,
                "fully_paid": fully_paid,
            })

        self._paid = True
        status_msg = ("✅ Balance fully settled!" if fully_paid
                      else f"₱ {max(remaining - amount, 0.0):,.2f} still remaining.")
        QMessageBox.information(
            self.ui, "Payment Processed",
            f"Payment of ₱{amount:,.2f} received from {name} via {mop}.\n{status_msg}"
        )
        self._reset()
        self.ui.close()

    def _reset(self):
        self.ui.pat_fullname.setReadOnly(False)
        self.ui.pat_fullname.setStyleSheet("")
        self.ui.pat_fullname.clear()
        self.ui.mop_label.setCurrentIndex(0)
        self.ui.amount_input.clear()
        self.ui.payment_amount.setText("₱ 0.00")
        self.ui.lbl_total_due.setText("₱ 0.00")
        self.ui.lbl_amount_paid.setText("₱ 0.00")
        self.ui.lbl_remaining.setText("₱ 0.00")
        self._list_model.setStringList([])
        self._prefill_service = ""

    def show(self):
        self.ui.show(); self.ui.raise_(); self.ui.activateWindow()

    def isVisible(self):
        return self.ui.isVisible()


class NewServiceWindow:
    def __init__(self, on_added_callback=None):
        self.on_added_callback = on_added_callback
        self.ui = load_ui(ui_path("new_service.ui"))
        self.ui.setWindowTitle("New Service")
        self.ui.add_serv.clicked.connect(self.add_service)

    def add_service(self):
        name     = self.ui.serv_name.text().strip()
        sessions = self.ui.serv_visit.text().strip()
        price    = self.ui.serv_price.text().strip()
        duration = self.ui.serv_dur.text().strip()
        desc     = self.ui.serv_desc.toPlainText().strip()

        if not name or not price:
            QMessageBox.warning(self.ui, "Missing Field",
                                "Please enter mandatory service specifications.")
            return

        data = {"name": name, "sessions": sessions, "price": price,
                "duration": duration, "desc": desc}
        if self.on_added_callback:
            self.on_added_callback(data)

        QMessageBox.information(self.ui, "Service Added",
                                f"Service '{name}' has been added successfully.")
        self._reset()
        self.ui.close()

    def _reset(self):
        for w in (self.ui.serv_name, self.ui.serv_visit,
                  self.ui.serv_price, self.ui.serv_dur):
            w.clear()
        self.ui.serv_desc.clear()

    def show(self):
        self.ui.show(); self.ui.raise_(); self.ui.activateWindow()

    def isVisible(self):
        return self.ui.isVisible()


class CreatePackageWindow:
    DEFAULT_SERVICES = ["Basic Facial", "Deep Cleanse Facial", "Body Scrub", "Relaxation Massage"]

    def __init__(self, on_created_callback=None):
        self.on_created_callback = on_created_callback
        self.ui = load_ui(ui_path("create_pack_tab.ui"))
        self.ui.setWindowTitle("Create Package")

        self.ui.custom_price.textChanged.connect(self._recalculate)
        self.ui.disc_price.textChanged.connect(self._recalculate)
        self.ui.create_pack.clicked.connect(self.create_package)
        self.ui.cancel_pack.clicked.connect(self.ui.close)

    def _recalculate(self):
        try:
            orig  = float(self.ui.custom_price.text() or 0)
            disc  = float(self.ui.disc_price.text() or 0)
            saved = orig * (disc / 100)
            final = orig - saved
            self.ui.orig_price.setText(f"{orig:,.2f}")
            self.ui.orig_pack.setText(f"{final:,.2f}")
            self.ui.discounted_price.setText(f"{saved:,.2f}")
        except ValueError:
            pass

    def create_package(self):
        name     = self.ui.pack_name.text().strip()
        sessions = self.ui.num_session.text().strip()
        price    = self.ui.custom_price.text().strip()
        desc     = self.ui.package_desc.toPlainText().strip()
        disc     = self.ui.disc_price.text().strip()

        if not name:
            QMessageBox.warning(self.ui, "Missing Field", "Please enter a package name.")
            return
        if not sessions:
            QMessageBox.warning(self.ui, "Missing Field", "Please enter the number of sessions.")
            return
        if not price:
            QMessageBox.warning(self.ui, "Missing Field", "Please enter a package price.")
            return

        data = {
            "name":     name,
            "sessions": sessions,
            "price":    price,
            "disc":     disc,
            "desc":     desc,
            "service":  name,
        }
        try:                                            # ← wrap callback
            if self.on_created_callback:
                self.on_created_callback(data)
        except Exception as e:
            print(f"Package creation callback error: {e}")

        QMessageBox.information(self.ui, "Package Created",
                                f"Package '{name}' has been created successfully.")
        self._reset()
        self.ui.close()                              # ← always runs now

    def _reset(self):
        self.ui.pack_name.clear(); self.ui.package_desc.clear(); self.ui.num_session.clear()
        self.ui.custom_price.clear(); self.ui.disc_price.clear()
        for lbl, val in ((self.ui.orig_price, "0000.00"), (self.ui.orig_pack,  "0.00"), (self.ui.discounted_price, "0.00")): lbl.setText(val)

    def show(self):
        self.ui.show(); self.ui.raise_(); self.ui.activateWindow()

    def isVisible(self):
        return self.ui.isVisible()


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN WINDOW
# ─────────────────────────────────────────────────────────────────────────────

class ElixirApp(QMainWindow):
    SAMPLE_PACKAGES = [
        "Glow Package", "Deep Cleanse", "Relax & Restore", "Premium Package", "Starter Pack"
    ]

    SERVICE_PRICES: dict[str, float] = {
        "General Checkup":       1500.0, "Follow-up":               800.0,  "Consultation":         1200.0,
        "Basic Facial":           900.0, "Deep Cleanse Facial":   1500.0,  "Body Scrub":           1200.0,
        "Relaxation Massage":    1800.0, "Glow Package":           1500.0,  "Deep Cleanse":         2200.0,
        "Relax & Restore":       3000.0, "Premium Package":       5000.0,  "Starter Pack":          900.0,
    }

    # Default session counts mirroring the seed data
    SERVICE_SESSIONS: dict[str, int] = {
        "General Checkup": 1, "Follow-up": 1, "Consultation": 1,
        "Basic Facial": 1, "Deep Cleanse Facial": 1, "Body Scrub": 1,
        "Relaxation Massage": 1, "Glow Package": 10, "Deep Cleanse": 40,
        "Relax & Restore": 15, "Premium Package": 5, "Starter Pack": 30,
    }

    def __init__(self):
        super().__init__()
        self.ui = load_ui(ui_path("elixir.ui"))
        self.setCentralWidget(self.ui.centralwidget)
        self.setWindowTitle("Elixir Clinical Manager")
        self.resize(self.ui.size())

        self._appointment_win = None
        self._payment_win     = None
        self._new_svc_win     = None
        self._pkg_win         = None

        self.patient_data_store: dict = {}

        self._known_services  = dict(self.SERVICE_PRICES)
        self._known_sessions  = dict(self.SERVICE_SESSIONS)   # service → total sessions

        self._invoice_counter = 0
        self._total_revenue   = 0.0
        self._pending_revenue = 0.0
        self._overdue_revenue = 0.0

        self._init_db_connection()

        self._last_date = QDate.currentDate()
        self._timer = QTimer()
        self._timer.timeout.connect(self._update_clock)
        self._timer.start(1000)
        self._update_clock()

        self.ui.appointment_button.clicked.connect(self._open_appointment)
        self.ui.new_packages.clicked.connect(self._open_create_package)

        self._setup_tab1_dashboard()
        self._setup_tab2_appointments()
        self._setup_tab4_revenue()
        self._setup_tab5_services()
        self._setup_tab6_patient_history()

        self.ui.lineEdit.textChanged.connect(lambda t: self._revenue_list.search(t))
        self.ui.pat_his_line.textChanged.connect(lambda t: self._filter_pat_history(t))

        if self.conn and self.cur:
            self._load_state_from_db()
        else:
            self._refresh_dashboard_stats()

    # ──────────────────────────────────────────────────────────────────────
    #  DATABASE
    # ──────────────────────────────────────────────────────────────────────

    def _init_db_connection(self):
        try:
            self.conn = psycopg2.connect(
                host='localhost', dbname='elixir', user='postgres',
                password='Devenosa143788.', port=5432
            )
            self.cur = self.conn.cursor()

            self.cur.execute('''
                CREATE TABLE IF NOT EXISTS patient (
                    patient_id SERIAL PRIMARY KEY,
                    first_name VARCHAR(50) NOT NULL,
                    last_name  VARCHAR(50) NOT NULL,
                    phone      VARCHAR(20),
                    email      VARCHAR(100),
                    last_visit VARCHAR(50)
                )
            ''')
            self.cur.execute('''
                CREATE TABLE IF NOT EXISTS package (
                    package_id   SERIAL PRIMARY KEY,
                    package_name VARCHAR(100) UNIQUE NOT NULL,
                    sessions     NUMERIC(10),
                    price        NUMERIC(10, 2)
                )
            ''')
            self.cur.execute('''
                CREATE TABLE IF NOT EXISTS appointment (
                    appointment_id SERIAL PRIMARY KEY,
                    patient_id     INT REFERENCES patient(patient_id)  ON DELETE SET NULL,
                    package_id     INT REFERENCES package(package_id)  ON DELETE SET NULL,
                    service_name   VARCHAR(100) NOT NULL,
                    doctor         VARCHAR(100),
                    status         VARCHAR(20),
                    appt_date      VARCHAR(50)
                )
            ''')
            self.cur.execute('''
                CREATE TABLE IF NOT EXISTS billing (
                    billing_id SERIAL PRIMARY KEY,
                    invoice_no VARCHAR(20) NOT NULL,
                    patient_id INT REFERENCES patient(patient_id) ON DELETE SET NULL,
                    pack_name  VARCHAR(100) NOT NULL,
                    amount     NUMERIC(10, 2) NOT NULL,
                    status     VARCHAR(20)
                )
            ''')

            # ── per-patient session tracker ──────────────────────────
            self.cur.execute('''
                CREATE TABLE IF NOT EXISTS patient_sessions (
                    session_id     SERIAL PRIMARY KEY,
                    patient_id     INT REFERENCES patient(patient_id) ON DELETE CASCADE,
                    service_name   VARCHAR(100) NOT NULL,
                    sessions_used  INT DEFAULT 0,
                    total_sessions INT DEFAULT 1,
                    completed      BOOLEAN DEFAULT FALSE,
                    UNIQUE (patient_id, service_name)
                )
            ''')

            self._seed_package_table()
            self.conn.commit()
            print("PostgreSQL Pipeline: Connected and verified.")
        except Exception as e:
            if self.conn:
                self.conn.rollback()
            QMessageBox.critical(self, "Database Initialization Fault",
                                 f"Database connection broken:\n{str(e)}")
            self.conn = None
            self.cur  = None

    def _seed_package_table(self):
        defaults = [
            ("General Checkup",    1,  1500.0), ("Follow-up",            1,   800.0),
            ("Consultation",       1,  1200.0), ("Basic Facial",          1,   900.0),
            ("Deep Cleanse Facial",1,  1500.0), ("Body Scrub",            1,  1200.0),
            ("Relaxation Massage", 1,  1800.0), ("Glow Package",         10,  1500.0),
            ("Deep Cleanse",      40,  2200.0), ("Relax & Restore",      15,  3000.0),
            ("Premium Package",    5,  5000.0), ("Starter Pack",         30,   900.0),
        ]
        for name, sessions, price in defaults:
            self.cur.execute("SELECT 1 FROM package WHERE package_name = %s", (name,))
            if not self.cur.fetchone():
                self.cur.execute(
                    "INSERT INTO package (package_name, sessions, price) VALUES (%s, %s, %s)",
                    (name, sessions, price)
                )

    # ──────────────────────────────────────────────────────────────────────
    #  SESSION HELPERS
    # ──────────────────────────────────────────────────────────────────────

    def _get_sessions(self, patient_name: str, service: str) -> tuple[int, int]:
        """Return (sessions_used, total_sessions) from in-memory store."""
        rec = self.patient_data_store.get(patient_name, {})
        sess = rec.get("sessions", {}).get(service, {})
        used  = sess.get("used",  0)
        total = sess.get("total", self._known_sessions.get(service, 1))
        return used, total

    def _increment_session(self, patient_name: str, service: str):
        """Increment sessions_used in memory and DB; mark completed if exhausted."""
        rec = self.patient_data_store.get(patient_name)
        if rec is None:
            return

        sessions = rec.setdefault("sessions", {})
        if service not in sessions:
            total = self._known_sessions.get(service, 1)
            sessions[service] = {"used": 0, "total": total, "completed": False}

        s = sessions[service]
        s["used"] = min(s["used"] + 1, s["total"])
        s["completed"] = s["used"] >= s["total"]

        # Persist to DB
        if self.conn and self.cur:
            try:
                name_parts = patient_name.split(" ", 1)
                f_name = name_parts[0]
                l_name = name_parts[1] if len(name_parts) > 1 else ""
                self.cur.execute(
                    "SELECT patient_id FROM patient WHERE first_name=%s AND last_name=%s",
                    (f_name, l_name)
                )
                p_row = self.cur.fetchone()
                if p_row:
                    p_id = p_row[0]
                    self.cur.execute("""
                        INSERT INTO patient_sessions (patient_id, service_name, sessions_used, total_sessions, completed)
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (patient_id, service_name) DO UPDATE
                            SET sessions_used  = EXCLUDED.sessions_used,
                                total_sessions = EXCLUDED.total_sessions,
                                completed      = EXCLUDED.completed
                    """, (p_id, service, s["used"], s["total"], s["completed"]))
                    self.conn.commit()
            except Exception as e:
                print(f"DB Session increment error: {e}")
                self.conn.rollback()

    def _is_sessions_exhausted(self, patient_name: str, service: str) -> bool:
        """Returns True if the patient has used up all sessions for this service."""
        rec = self.patient_data_store.get(patient_name, {})
        s   = rec.get("sessions", {}).get(service, {})
        return s.get("completed", False)

    # ──────────────────────────────────────────────────────────────────────
    #  STATE LOAD
    # ──────────────────────────────────────────────────────────────────────

    def _load_state_from_db(self):
        today_str        = QDate.currentDate().toString("MMMM d, yyyy")
        current_date_obj = QDate.currentDate()

        # ── Packages ──────────────────────────────────────────────
        try:
            self.cur.execute("SELECT package_name, sessions, price FROM package ORDER BY package_id")
            for name, sessions, price in self.cur.fetchall():
                price_f = float(price) if price else 0.0
                sess_i  = int(float(sessions)) if sessions else 1
                self._known_services[name] = price_f
                self._known_sessions[name] = sess_i
                self._services_grid.add_package(name, [name], sessions, f"₱{price_f:,.2f}")
        except Exception as e:
            print(f"State Recovery — Package Mapping fault: {e}")

        # ── Patients ──────────────────────────────────────────────
        try:
            self.cur.execute(
                "SELECT patient_id, first_name, last_name, phone, email, last_visit FROM patient ORDER BY patient_id"
            )
            table = self.ui.pat_his_tablewidget
            table.setRowCount(0)
            for p_id, first, last, phone, email, last_visit in self.cur.fetchall():
                full_name = f"{first} {last}".strip()
                self.patient_data_store[full_name] = {
                    "email": email or "", "phone": phone or "",
                    "appointments": [], "balances": {}, "sessions": {}
                }
                row = table.rowCount(); table.insertRow(row)
                for col, val in enumerate([str(row + 1), full_name, email or "", phone or ""]):
                    table.setItem(row, col, QTableWidgetItem(val))
            self.ui.label_2.setText(f"{table.rowCount()} Total Patient(s)")
        except Exception as e:
            print(f"State Recovery — Patient Profile fault: {e}")

        # ── Session tracker ───────────────────────────────────────
        try:
            self.cur.execute("""
                SELECT p.first_name, p.last_name, ps.service_name, ps.sessions_used, ps.total_sessions, ps.completed
                FROM patient_sessions ps
                JOIN patient p ON ps.patient_id = p.patient_id
            """)
            for first, last, service, used, total, completed in self.cur.fetchall():
                full_name = f"{first} {last}".strip()
                rec = self.patient_data_store.get(full_name)
                if rec is not None:
                    rec.setdefault("sessions", {})[service] = {
                        "used":      int(used),
                        "total":     int(total),
                        "completed": bool(completed),
                    }
        except Exception as e:
            print(f"State Recovery — Session tracker fault: {e}")

        # ── Appointments ──────────────────────────────────────────
        try:
            self.cur.execute("""
                SELECT p.first_name, p.last_name, a.service_name,
                       a.doctor, a.status, a.appt_date
                FROM appointment a
                JOIN patient p ON a.patient_id = p.patient_id
                ORDER BY a.appointment_id
            """)
            self._dashboard_list.clear_cards()
            self._appt_list.clear_cards()

            for first, last, service, doctor, status, date in self.cur.fetchall():
                full_name = f"{first} {last}".strip()
                if full_name in self.patient_data_store:
                    self.patient_data_store[full_name]["appointments"].append({
                        "date": date, "service": service,
                        "status": status, "doctor": doctor,
                    })

                base_fee   = self._known_services.get(service, 0.0)
                appt_qdate = QDate.fromString(date, "MMMM d, yyyy")

                # Appointments for patients who finished all sessions → skip entirely
                if self._is_sessions_exhausted(full_name, service):
                    continue

                used, total = self._get_sessions(full_name, service)
                is_past_due = (appt_qdate.isValid()
                               and appt_qdate < current_date_obj
                               and status != "Completed")

                if is_past_due or status == "Overdue":
                    status = "Overdue"
                    self._dashboard_list.add_card(
                        full_name, service, doctor, status="Overdue",
                        on_complete=self._on_appointment_complete,
                        appt_date=date, balance=base_fee,
                        sessions_used=used, total_sessions=total,
                    )
                elif date == today_str and status != "Completed":
                    self._dashboard_list.add_card(
                        full_name, service, doctor, status=status,
                        on_complete=self._on_appointment_complete,
                        appt_date=date, balance=base_fee,
                        sessions_used=used, total_sessions=total,
                    )
                elif status == "Scheduled" and appt_qdate.isValid() and appt_qdate > current_date_obj:
                    self._appt_list.update_or_add_card(
                        full_name, service, doctor, status="Scheduled",
                        on_complete=self._on_appointment_complete,
                        date_label=date, balance=base_fee,
                        sessions_used=used, total_sessions=total,
                    )
        except Exception as e:
            print(f"State Recovery — Appointment Ledger fault: {e}")

        # ── Billing ───────────────────────────────────────────────
        try:
            self.cur.execute("""
                SELECT b.invoice_no, p.first_name, p.last_name, b.pack_name, b.amount, b.status
                FROM billing b
                JOIN patient p ON b.patient_id = p.patient_id
                ORDER BY b.billing_id
            """)
            self._revenue_list.clear_cards()
            self._total_revenue = self._pending_revenue = self._overdue_revenue = 0.0

            for inv_no, first, last, service, amount, status in self.cur.fetchall():
                full_name = f"{first} {last}".strip()
                amt_f     = float(amount)
                self._revenue_list.add_card(inv_no, full_name, service, amt_f, status=status)

                try:
                    num = int(inv_no.replace("INV-", ""))
                    if num > self._invoice_counter:
                        self._invoice_counter = num
                except ValueError:
                    pass

                if status == "Paid":    self._total_revenue   += amt_f
                elif status == "Partial": self._total_revenue += amt_f
                elif status == "Pending": self._pending_revenue += amt_f
                elif status == "Overdue": self._overdue_revenue += amt_f

                if full_name in self.patient_data_store:
                    balances = self.patient_data_store[full_name].setdefault("balances", {})
                    if service not in balances:
                        balances[service] = {
                            "total_due":   self._known_services.get(service, amt_f),
                            "amount_paid": 0.0,
                        }
                    if status in ("Paid", "Partial"):
                        balances[service]["amount_paid"] += amt_f

            self._sync_all_card_balances()
            self._refresh_revenue_totals()
        except Exception as e:
            print(f"State Recovery — Revenue fault: {e}")

        self._refresh_dashboard_stats()

    # ──────────────────────────────────────────────────────────────────────
    #  CLOSE / CLOCK
    # ──────────────────────────────────────────────────────────────────────

    def closeEvent(self, event):
        if hasattr(self, 'cur') and self.cur:   self.cur.close()
        if hasattr(self, 'conn') and self.conn: self.conn.close()
        event.accept()

    def _update_clock(self):
        now = QDateTime.currentDateTime()
        self.ui.dateTimeEdit.setDateTime(now)
        today = now.date()
        if today != self._last_date:
            self._last_date = today
            self._refresh_dashboard_for_today()

    # ──────────────────────────────────────────────────────────────────────
    #  TAB SETUP
    # ──────────────────────────────────────────────────────────────────────

    def _setup_tab1_dashboard(self):
        self.ui.schedule_tablewidget.hide()
        self._dashboard_list = AppointmentsListWidget(show_complete_btn=True, today_only=True)
        layout = self.ui.tab.layout()
        if layout:
            layout.replaceWidget(self.ui.schedule_tablewidget, self._dashboard_list)

    def _setup_tab2_appointments(self):
        tab_layout = self.ui.tab_2.layout()
        if self.ui.appointment_tablewidget:
            tab_layout.removeWidget(self.ui.appointment_tablewidget)
            self.ui.appointment_tablewidget.deleteLater()
        self._appt_list = AppointmentsListWidget(show_complete_btn=False, today_only=False)
        tab_layout.addWidget(self._appt_list)

    def _setup_tab4_revenue(self):
        tab_layout = self.ui.tab_4.layout()
        old_table  = self.ui.appointment_tablewidget_2
        tab_layout.removeWidget(old_table); old_table.deleteLater()
        self._revenue_list = RevenueListWidget()
        tab_layout.addWidget(self._revenue_list)
        self._refresh_revenue_totals()

    def _setup_tab5_services(self):
        target_layout = self.ui.tab_5.layout()
        for i in range(target_layout.count()):
            item = target_layout.itemAt(i)
            if item and item.spacerItem():
                target_layout.removeItem(item)
                break
        self._services_grid = ServicesGridWidget()
        target_layout.addWidget(self._services_grid)

    def _setup_tab6_patient_history(self):
        table = self.ui.pat_his_tablewidget
        table.setColumnCount(4)
        table.setHorizontalHeaderLabels(["ID", "Name", "Email", "Phone"])
        table.setColumnHidden(2, True); table.setColumnHidden(3, True)
        table.horizontalHeader().setStretchLastSection(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.itemClicked.connect(self._show_patient_info)

        appt = self.ui.pat_appt_tablewidget
        appt.setColumnCount(6)
        appt.setHorizontalHeaderLabels(
            ["Date", "Service", "Doctor", "Status", "Sessions", "Balance Due", "Paid"]
        )
        appt.horizontalHeader().setStretchLastSection(True)
        appt.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

        pkg = self.ui.tableWidget_10
        pkg.setColumnCount(3)
        pkg.setHorizontalHeaderLabels(["Package", "Date", "Amount"])
        pkg.horizontalHeader().setStretchLastSection(True)
        pkg.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

    # ──────────────────────────────────────────────────────────────────────
    #  DASHBOARD REFRESH
    # ──────────────────────────────────────────────────────────────────────

    def _refresh_dashboard_stats(self):
        self.ui.today_count.setText(str(self._dashboard_list.card_count()))
        self.ui.active_count.setText(str(len(self.patient_data_store)))

    def _refresh_dashboard_for_today(self):
        today     = QDate.currentDate()
        today_str = today.toString("MMMM d, yyyy")

        for rec in self.patient_data_store.values():
            for appt in rec["appointments"]:
                if appt["status"] == "Scheduled":
                    appt_date = QDate.fromString(appt["date"], "MMMM d, yyyy")
                    if appt_date.isValid() and appt_date < today:
                        appt["status"] = "Overdue"

        self._dashboard_list.clear_cards()
        for name, rec in self.patient_data_store.items():
            for appt in rec["appointments"]:
                if appt["status"] == "Completed":
                    continue
                if appt["date"] != today_str and appt["status"] != "Overdue":
                    continue
                # Skip if sessions exhausted
                if self._is_sessions_exhausted(name, appt["service"]):
                    continue
                svc      = appt["service"]
                b        = rec.get("balances", {}).get(svc, {})
                balance  = max(b.get("total_due", 0.0) - b.get("amount_paid", 0.0), 0.0)
                used, total = self._get_sessions(name, svc)
                self._dashboard_list.add_card(
                    name, svc,
                    doctor=appt.get("doctor", "Unassigned"),
                    status=appt["status"],
                    on_complete=self._on_appointment_complete,
                    appt_date=appt["date"], balance=balance,
                    sessions_used=used, total_sessions=total,
                )

        self._appt_list.clear_cards()
        for name, rec in self.patient_data_store.items():
            for appt in rec["appointments"]:
                if appt["status"] != "Scheduled":
                    continue
                if self._is_sessions_exhausted(name, appt["service"]):
                    continue
                svc     = appt["service"]
                b       = rec.get("balances", {}).get(svc, {})
                balance = max(b.get("total_due", 0.0) - b.get("amount_paid", 0.0), 0.0)
                used, total = self._get_sessions(name, svc)
                self._appt_list.update_or_add_card(
                    name, svc,
                    doctor=appt.get("doctor", "Unassigned"),
                    status="Scheduled",
                    on_complete=self._on_appointment_complete,
                    date_label=appt["date"], balance=balance,
                    sessions_used=used, total_sessions=total,
                )

        self._refresh_dashboard_stats()

    # ──────────────────────────────────────────────────────────────────────
    #  APPOINTMENT COMPLETION  (core session logic lives here)
    # ──────────────────────────────────────────────────────────────────────

    def _on_appointment_complete(self, patient_name: str, service: str, doctor: str,
                                 on_paid=None, on_cancelled=None):

        amount   = self._known_services.get(service, self.SERVICE_PRICES.get(service, 0.0))
        rec      = self.patient_data_store.get(patient_name, {})
        balances = rec.get("balances", {})

        remaining = 0.0
        if service in balances:
            remaining = max(balances[service]["total_due"] - balances[service]["amount_paid"], 0.0)

        # ── Helper: mark appointment completed in memory + DB ──────
        def _mark_appt_completed_in_db(appt_date_str: str):
            if self.conn and self.cur:
                try:
                    self.cur.execute(
                        "UPDATE appointment SET status='Completed' "
                        "WHERE service_name=%s AND appt_date=%s AND status!='Completed'",
                        (service, appt_date_str)
                    )
                    self.conn.commit()
                except Exception as e:
                    print(f"DB appt update error: {e}")
                    self.conn.rollback()

        # ── Helper: reschedule in DB ───────────────────────────────
        def _insert_next_appt_in_db(next_date_str: str, p_id, pkg_id):
            if self.conn and self.cur:
                try:
                    self.cur.execute(
                        """INSERT INTO appointment
                               (patient_id, package_id, service_name, doctor, status, appt_date)
                           VALUES (%s, %s, %s, %s, %s, %s)""",
                        (p_id, pkg_id, service, doctor, "Scheduled", next_date_str)
                    )
                    self.conn.commit()
                except Exception as e:
                    print(f"DB rescheduling error: {e}")
                    self.conn.rollback()

        def _get_patient_ids():
            p_id = pkg_id = None
            if self.conn and self.cur:
                try:
                    parts  = patient_name.split(" ", 1)
                    f_name = parts[0]
                    l_name = parts[1] if len(parts) > 1 else ""
                    self.cur.execute(
                        "SELECT patient_id FROM patient WHERE first_name=%s AND last_name=%s",
                        (f_name, l_name)
                    )
                    row = self.cur.fetchone()
                    if row:
                        p_id = row[0]
                    self.cur.execute(
                        "SELECT package_id FROM package WHERE package_name=%s", (service,)
                    )
                    row = self.cur.fetchone()
                    if row:
                        pkg_id = row[0]
                except Exception as e:
                    print(f"DB id lookup error: {e}")
            return p_id, pkg_id

        # ── STEP 1: Increment session counter ─────────────────────
        self._increment_session(patient_name, service)
        used, total = self._get_sessions(patient_name, service)
        sessions_exhausted = self._is_sessions_exhausted(patient_name, service)

        # ── STEP 2: Find and mark the current appointment done ─────
        completed_date = ""
        if rec:
            for appt in reversed(rec["appointments"]):
                if appt["status"] != "Completed":
                    appt["status"] = "Completed"
                    completed_date = appt["date"]
                    break
        if completed_date:
            _mark_appt_completed_in_db(completed_date)

        # ── STEP 3: Update visit counter in patient history panel ──
        if self.ui.pat_name.text() == patient_name and rec:
            self.ui.pat_visit.setText(
                str(sum(1 for a in rec["appointments"] if a["status"] == "Completed"))
            )

        # ── STEP 4: Zero-balance path ──────────────────────────────
        if remaining <= 0.005 and service in balances:
            if on_paid:
                on_paid()

            if sessions_exhausted:
                # ── ALL SESSIONS COMPLETE — no reschedule ──────────
                self._refresh_dashboard_for_today()
                self._sync_all_card_balances()
                self._refresh_dashboard_stats()
                if self.ui.pat_name.text() == patient_name and rec:
                    self._populate_appt_table(rec)
                QMessageBox.information(
                    self, "Package Complete 🎉",
                    f"✅  {patient_name} has completed ALL {total} sessions of\n"
                    f'"{service}".\n\n'
                    "This package will no longer appear in Appointments or Dashboard.\n"
                    "Full history is available in the Patient History tab."
                )
            else:
                # ── More sessions remain — auto-reschedule ─────────
                next_date_str = QDate.currentDate().addDays(7).toString("MMMM d, yyyy")
                if rec:
                    rec["appointments"].append({
                        "date": next_date_str,
                        "service": service, "doctor": doctor, "status": "Scheduled",
                    })
                p_id, pkg_id = _get_patient_ids()
                _insert_next_appt_in_db(next_date_str, p_id, pkg_id)

                svc_price = self._known_services.get(service, self.SERVICE_PRICES.get(service, 0.0))
                self._appt_list.update_or_add_card(
                    patient_name, service, doctor=doctor,
                    status="Scheduled",
                    on_complete=self._on_appointment_complete,
                    date_label=next_date_str, balance=svc_price,
                    sessions_used=used, total_sessions=total,
                )
                self._refresh_dashboard_for_today()
                self._sync_all_card_balances()
                self._refresh_dashboard_stats()
                if self.ui.pat_name.text() == patient_name and rec:
                    self._populate_appt_table(rec)
                QMessageBox.information(
                    self, "Session Completed",
                    f"✅  Session {used}/{total} completed — no balance due for {patient_name}.\n"
                    f"📅  Next session auto-scheduled for {next_date_str}.\n"
                    f"🔄  {total - used} session(s) remaining."
                )
            return

        # ── STEP 5: Outstanding balance path ──────────────────────
        def _after_payment(data: dict):
            self._on_payment_processed(data)

            # Re-read remaining after payment
            b_now       = balances.get(service, {})
            updated_rem = max(b_now.get("total_due", 0.0) - b_now.get("amount_paid", 0.0), 0.0)

            if on_paid:
                on_paid()

            if updated_rem > 0:
                for card in self._dashboard_list._cards:
                    if (card._patient_name == patient_name
                            and card._service == service
                            and card._status == "Completed"):
                        card.update_balance(updated_rem)
                        break

            if sessions_exhausted:
                # Sessions done — do NOT reschedule
                self._refresh_dashboard_for_today()
                self._sync_all_card_balances()
                self._refresh_dashboard_stats()
                if self.ui.pat_name.text() == patient_name and rec:
                    self._populate_appt_table(rec)
                QMessageBox.information(
                    self, "Package Complete 🎉",
                    f"✅  {patient_name} has completed ALL {total} sessions of\n"
                    f'"{service}".\n\n'
                    "This package will no longer appear in Appointments or Dashboard.\n"
                    "Full history is available in the Patient History tab."
                )
            else:
                # Reschedule next session
                next_date_str = QDate.currentDate().addDays(7).toString("MMMM d, yyyy")
                if rec:
                    rec["appointments"].append({
                        "date": next_date_str,
                        "service": service, "doctor": doctor, "status": "Scheduled",
                    })
                p_id, pkg_id = _get_patient_ids()
                _insert_next_appt_in_db(next_date_str, p_id, pkg_id)

                svc_price = self._known_services.get(service, self.SERVICE_PRICES.get(service, 0.0))
                self._appt_list.update_or_add_card(
                    patient_name, service, doctor=doctor,
                    status="Scheduled",
                    on_complete=self._on_appointment_complete,
                    date_label=next_date_str, balance=svc_price,
                    sessions_used=used, total_sessions=total,
                )
                self._refresh_dashboard_for_today()
                self._sync_all_card_balances()
                self._refresh_dashboard_stats()
                if self.ui.pat_name.text() == patient_name and rec:
                    self._populate_appt_table(rec)
                QMessageBox.information(
                    self, "Appointment Completed",
                    f"✅  {patient_name}'s session {used}/{total} marked as Completed.\n"
                    f"📅  Next session auto-scheduled for {next_date_str}.\n"
                    f"🔄  {total - used} session(s) remaining."
                )

        pay_win = PaymentWindow(
            on_paid_callback=_after_payment,
            on_cancelled_callback=on_cancelled,
            patient_store=self.patient_data_store,
            prefill_name=patient_name,
            prefill_amount=amount,
            prefill_service=service,
        )
        pay_win.show()
        self._payment_win = pay_win

    # ──────────────────────────────────────────────────────────────────────
    #  PAYMENT
    # ──────────────────────────────────────────────────────────────────────

    def _open_payment(self):
        if self._payment_win is None or not self._payment_win.isVisible():
            self._payment_win = PaymentWindow(
                on_paid_callback=self._open_standalone_payment_processed,
                patient_store=self.patient_data_store,
            )
        self._payment_win.show()

    def _open_standalone_payment_processed(self, data: dict):
        self._on_payment_processed(data)
        name = data["name"]
        rec  = self.patient_data_store.get(name)
        if rec and self.ui.pat_name.text() == name:
            self._populate_appt_table(rec)
        self._refresh_dashboard_stats()

    def _on_payment_processed(self, data: dict):
        self._invoice_counter += 1
        inv_no     = f"INV-{self._invoice_counter:03d}"
        name       = data["name"]
        service    = data.get("service") or "General Payment"
        amount     = data["amount"]
        fully_paid = data.get("fully_paid", True)

        rec = self.patient_data_store.get(name)
        if rec:
            rec.setdefault("balances", {})
            if service in rec["balances"]:
                rec["balances"][service]["amount_paid"] += amount
            else:
                rec["balances"][service] = {
                    "total_due":   self._known_services.get(service, amount),
                    "amount_paid": amount,
                }

        status = "Paid" if fully_paid else "Partial"
        self._revenue_list.add_card(inv_no, name, service, amount, status=status)

        if self.conn and self.cur:
            try:
                parts  = name.split(" ", 1)
                f_name = parts[0]
                l_name = parts[1] if len(parts) > 1 else ""
                self.cur.execute(
                    "SELECT patient_id FROM patient WHERE first_name=%s AND last_name=%s",
                    (f_name, l_name)
                )
                p_row = self.cur.fetchone()
                if p_row:
                    patient_id = p_row[0]
                else:
                    today_str = QDate.currentDate().toString("MMMM d, yyyy")
                    p_phone   = rec.get("phone", "") if rec else ""
                    p_email   = rec.get("email", "") if rec else ""
                    self.cur.execute(
                        "INSERT INTO patient (first_name, last_name, phone, email, last_visit) "
                        "VALUES (%s, %s, %s, %s, %s) RETURNING patient_id",
                        (f_name, l_name, p_phone, p_email, today_str)
                    )
                    patient_id = self.cur.fetchone()[0]
                self.cur.execute(
                    "INSERT INTO billing (invoice_no, patient_id, pack_name, amount, status) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (inv_no, patient_id, service, amount, status)
                )
                self.conn.commit()
            except Exception as e:
                print(f"DB Billing fault: {e}")
                self.conn.rollback()

        self._total_revenue += amount
        self._pending_revenue = sum(
            max(b["total_due"] - b["amount_paid"], 0.0)
            for r in self.patient_data_store.values()
            for b in r.get("balances", {}).values()
        )
        self._sync_all_card_balances()
        self._refresh_revenue_totals()

    # ──────────────────────────────────────────────────────────────────────
    #  CARD BALANCE SYNC
    # ──────────────────────────────────────────────────────────────────────

    def _sync_all_card_balances(self):
        for card_list in (self._dashboard_list, self._appt_list):
            for card in card_list._cards:
                rec      = self.patient_data_store.get(card._patient_name, {})
                balances = rec.get("balances", {})
                if card._service in balances:
                    b   = balances[card._service]
                    rem = max(b["total_due"] - b["amount_paid"], 0.0)
                    card.update_balance(rem)
                # Also sync session counter
                used, total = self._get_sessions(card._patient_name, card._service)
                card.update_sessions(used, total)

    def _refresh_revenue_totals(self):
        self.ui.total_count.setText(f"₱{self._total_revenue:,.2f}")
        self.ui.pending_count.setText(f"₱{self._pending_revenue:,.2f}")
        self.ui.overdue_count.setText(f"₱{self._overdue_revenue:,.2f}")

    # ──────────────────────────────────────────────────────────────────────
    #  WINDOW OPENERS
    # ──────────────────────────────────────────────────────────────────────

    def _open_appointment(self):
        if self._appointment_win is None or not self._appointment_win.isVisible():
            self._appointment_win = AppointmentWindow(
                on_booked_callback=self._on_appointment_booked,
                services=dict(self._known_services),
            )
            self._appointment_win.set_session_check_callback(self._is_sessions_exhausted)
            self._appointment_win.reset_form()
        self._appointment_win.show()

    def _open_new_service(self):
        if self._new_svc_win is None or not self._new_svc_win.isVisible():
            self._new_svc_win = NewServiceWindow(on_added_callback=self._on_service_added)
        self._new_svc_win.show()

    def _open_create_package(self):
        if self._pkg_win is None or not self._pkg_win.isVisible():
            self._pkg_win = CreatePackageWindow(on_created_callback=self._on_package_created)
        self._pkg_win.show()

    # ──────────────────────────────────────────────────────────────────────
    #  BOOKING
    # ──────────────────────────────────────────────────────────────────────

    def _on_appointment_booked(self, data: dict):
        name       = data["name"]
        first_name = data["first_name"]
        last_name  = data["last_name"]
        appt_date  = data.get("date", QDate.currentDate().toString("MMMM d, yyyy"))
        service    = data["service"]

        # Duplicate booking guard
        if name in self.patient_data_store:
            for existing in self.patient_data_store[name]["appointments"]:
                if existing["date"] == appt_date:
                    QMessageBox.critical(
                        self._appointment_win.ui, "Duplicate Booking",
                        f"{name} already has an appointment on {appt_date}."
                    )
                    return

        patient_id = package_id = None
        if self.conn and self.cur:
            try:
                self.cur.execute(
                    "SELECT patient_id FROM patient WHERE first_name=%s AND last_name=%s",
                    (first_name, last_name)
                )
                p_row = self.cur.fetchone()
                if p_row:
                    patient_id = p_row[0]
                else:
                    self.cur.execute(
                        "INSERT INTO patient (first_name, last_name, phone, email, last_visit) "
                        "VALUES (%s, %s, %s, %s, %s) RETURNING patient_id",
                        (first_name, last_name, data["phone"], data["email"], appt_date)
                    )
                    patient_id = self.cur.fetchone()[0]

                self.cur.execute(
                    "SELECT package_id FROM package WHERE package_name=%s", (service,)
                )
                pkg_row = self.cur.fetchone()
                if pkg_row:
                    package_id = pkg_row[0]
                else:
                    clean_svc = service.replace(" Facial", "").strip()
                    self.cur.execute(
                        "SELECT package_id FROM package WHERE package_name ILIKE %s",
                        (f"%{clean_svc}%",)
                    )
                    fb = self.cur.fetchone()
                    if fb:
                        package_id = fb[0]

                self.cur.execute(
                    "INSERT INTO appointment "
                    "(patient_id, package_id, service_name, doctor, status, appt_date) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (patient_id, package_id, service, "Unassigned", "Scheduled", appt_date)
                )
                self.conn.commit()
            except Exception as db_err:
                print(f"DB Appointment registration error: {db_err}")
                self.conn.rollback()

        if name not in self.patient_data_store:
            self.patient_data_store[name] = {
                "email": data["email"], "phone": data["phone"],
                "appointments": [], "balances": {}, "sessions": {},
            }
            his_table = self.ui.pat_his_tablewidget
            idx       = his_table.rowCount()
            his_table.insertRow(idx)
            for col, val in enumerate([str(idx + 1), name, data["email"], data["phone"]]):
                his_table.setItem(idx, col, QTableWidgetItem(val))
            his_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.ui.label_2.setText(f"{his_table.rowCount()} Total Patient(s)")

        self.patient_data_store[name]["appointments"].append({
            "date": appt_date,
            "service": service, "status": "Scheduled", "doctor": "Unassigned",
        })

        # Initialise session tracker entry if not yet present
        rec = self.patient_data_store[name]
        if service not in rec.get("sessions", {}):
            total = self._known_sessions.get(service, 1)
            rec.setdefault("sessions", {})[service] = {
                "used": 0, "total": total, "completed": False
            }

        svc_price = self._known_services.get(service, self.SERVICE_PRICES.get(service, 0.0))
        if service not in rec["balances"]:
            rec["balances"][service] = {"total_due": svc_price, "amount_paid": 0.0}
        else:
            rec["balances"][service]["total_due"] += svc_price

        used, total = self._get_sessions(name, service)
        self._dashboard_list.add_card(
            name, service,
            doctor="Unassigned", status="Scheduled",
            on_complete=self._on_appointment_complete,
            appt_date=appt_date, balance=svc_price,
            sessions_used=used, total_sessions=total,
        )
        self._refresh_dashboard_stats()

    def _on_service_added(self, data: dict):
        name     = data["name"]
        price    = float(data["price"]) if data.get("price") else 0.0
        sessions = int(data.get("sessions") or 1)
        self._known_services[name] = price
        self._known_sessions[name] = sessions
        if self._appointment_win and self._appointment_win.isVisible():
            self._appointment_win.add_service_to_combo(name, price)
        if self._pkg_win and self._pkg_win.isVisible():
            combo = getattr(self._pkg_win.ui, "service_label", None)
            if combo and combo.findText(name) == -1:
                combo.addItem(name)

    def _on_package_created(self, data: dict):
        name     = data["name"]
        price    = float(data["price"]) if data.get("price") else 0.0
        sessions = int(float(data.get("sessions") or 1))
        self._known_services[name] = price
        self._known_sessions[name] = sessions
        if self._appointment_win and self._appointment_win.isVisible():
            self._appointment_win.add_service_to_combo(name, price)

        desc_lines = [data["service"]]
        if data.get("desc"):
            desc_lines.append(data["desc"])
        self._services_grid.add_package(
            name, desc_lines, sessions,
            f"₱{price:,.2f}" if data["price"] else "—"
        )

        if self.conn and self.cur:
            try:
                self.cur.execute(
                    "INSERT INTO package (package_name, sessions, price) VALUES (%s, %s, %s)",
                    (name, sessions, price)
                )
                self.conn.commit()
            except Exception as e:
                print(f"DB Package insert error: {e}")
                self.conn.rollback()

    # ──────────────────────────────────────────────────────────────────────
    #  PATIENT HISTORY
    # ──────────────────────────────────────────────────────────────────────

    def _filter_pat_history(self, text: str):
        table = self.ui.pat_his_tablewidget
        t     = text.lower()
        for row in range(table.rowCount()):
            name_item = table.item(row, 1)
            table.setRowHidden(
                row,
                not (not t or (name_item and t in name_item.text().lower()))
            )

    def _show_patient_info(self, item):
        name = self.ui.pat_his_tablewidget.item(item.row(), 1).text()
        if name not in self.patient_data_store:
            return
        rec = self.patient_data_store[name]
        self.ui.pat_name.setText(name)
        self.ui.pat_email.setText(rec["email"])
        self.ui.pat_phone.setText(rec["phone"])
        self.ui.pat_visit.setText(
            str(sum(1 for a in rec["appointments"] if a["status"] == "Completed"))
        )
        self._populate_appt_table(rec)

    def _populate_appt_table(self, rec: dict):
        """
        Fills the patient history appointment table.
        Adds a Sessions column and labels the row "All Sessions Done ✅"
        when the package is fully consumed.
        """
        appt_table = self.ui.pat_appt_tablewidget
        appt_table.setRowCount(0)
        balances = rec.get("balances", {})
        sessions = rec.get("sessions", {})

        for appt in rec["appointments"]:
            svc    = appt["service"]
            status = appt["status"]
            b      = balances.get(svc, {})
            s      = sessions.get(svc, {})

            total_due   = b.get("total_due",   0.0)
            amount_paid = b.get("amount_paid", 0.0)
            remaining   = max(total_due - amount_paid, 0.0)
            used        = s.get("used",  0)
            total       = s.get("total", self._known_sessions.get(svc, 1))
            exhausted   = s.get("completed", False)

            r = appt_table.rowCount()
            appt_table.insertRow(r)

            appt_table.setItem(r, 0, QTableWidgetItem(f"{appt['date']}"))
            appt_table.setItem(r, 1, QTableWidgetItem(svc))
            appt_table.setItem(r, 2, QTableWidgetItem(appt.get("doctor", "Unassigned")))

            # Status cell
            status_item = QTableWidgetItem(status)
            if status == "Scheduled":   status_item.setForeground(Qt.GlobalColor.blue)
            elif status == "Completed": status_item.setForeground(Qt.GlobalColor.darkGreen)
            elif status == "Overdue":   status_item.setForeground(Qt.GlobalColor.red)
            appt_table.setItem(r, 3, status_item)

            # Sessions cell  ← NEW column 4
            if exhausted:
                sess_item = QTableWidgetItem(f"✅ All {total} Done")
                sess_item.setForeground(Qt.GlobalColor.darkGreen)
            else:
                sess_item = QTableWidgetItem(f"{used}/{total}")
                sess_item.setForeground(Qt.GlobalColor.darkMagenta)
            appt_table.setItem(r, 4, sess_item)

            # Balance Due  → column 5
            if status == "Scheduled":
                bal_item  = QTableWidgetItem("Pending Payment")
                bal_item.setForeground(Qt.GlobalColor.darkYellow)
                paid_item = QTableWidgetItem("-")
                paid_item.setForeground(Qt.GlobalColor.gray)
            elif status == "Completed":
                if exhausted and remaining <= 0:
                    bal_text  = "Paid ✅"
                    bal_color = Qt.GlobalColor.darkGreen
                elif remaining <= 0 and total_due > 0:
                    bal_text  = "Paid"
                    bal_color = Qt.GlobalColor.darkGreen
                elif total_due == 0:
                    bal_text  = "-"
                    bal_color = Qt.GlobalColor.gray
                else:
                    bal_text  = f"₱{remaining:,.2f}"
                    bal_color = Qt.GlobalColor.red
                bal_item  = QTableWidgetItem(bal_text)
                bal_item.setForeground(bal_color)
                paid_item = QTableWidgetItem(f"₱{amount_paid:,.2f}" if amount_paid > 0 else "-")
                paid_item.setForeground(Qt.GlobalColor.darkGreen if amount_paid > 0 else Qt.GlobalColor.gray)
            else:  # Overdue
                bal_item  = QTableWidgetItem(f"₱{remaining:,.2f}" if remaining > 0 else "-")
                bal_item.setForeground(Qt.GlobalColor.red if remaining > 0 else Qt.GlobalColor.gray)
                paid_item = QTableWidgetItem(f"₱{amount_paid:,.2f}" if amount_paid > 0 else "-")
                paid_item.setForeground(Qt.GlobalColor.darkGreen if amount_paid > 0 else Qt.GlobalColor.gray)

            appt_table.setItem(r, 5, bal_item)
            appt_table.setItem(r, 6, paid_item)

            # Highlight the entire row green if sessions are exhausted
            if exhausted:
                for col in range(appt_table.columnCount()):
                    cell = appt_table.item(r, col)
                    if cell:
                        cell.setBackground(Qt.GlobalColor.darkGreen)
                        cell.setForeground(Qt.GlobalColor.white)


# ─────────────────────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app   = QApplication(sys.argv)
    login = LoginWindow()
    login.show()
    sys.exit(app.exec())