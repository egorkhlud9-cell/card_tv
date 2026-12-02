#include <QApplication>
#include <QDateTime>
#include <QDesktopServices>
#include <QFile>
#include <QKeyEvent>
#include <QLinearGradient>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QPainter>
#include <QProcess>
#include <QStandardPaths>
#include <QTimer>
#include <QUrl>
#include <QUrlQuery>
#include <QJsonDocument>
#include <QJsonObject>
#include <QWidget>
#include <algorithm>

class ZeroTV final : public QWidget {
    int section_ = 0;
    int focus_ = 0;
    qreal pulse_ = 0.0;
    qreal bootProgress_ = 0.0;
    bool booting_ = true;
    bool pulseForward_ = true;
    bool remoteBusy_ = false;
    QString notice_ = "ZERO TV READY";
    const QStringList nav_{"Home", "Discover", "Apps", "Library", "Settings"};
    struct Card { QString title, subtitle, tag; QColor color; };
    const QList<Card> cards_{
        {"Continue watching", "Resume your last session", "RESUME", QColor("#244d68")},
        {"YouTube", "Videos, music and creators", "APP", QColor("#71302c")},
        {"Your media", "Browse files on this device", "LOCAL", QColor("#2c5548")},
        {"Discover", "Find something worth watching", "EXPLORE", QColor("#4b3b69")}
    };
    QNetworkAccessManager network_;
    QTimer pollTimer_;

    static void label(QPainter& p, int x, int y, const QString& value, int size,
                      const QColor& color, QFont::Weight weight = QFont::Normal) {
        QFont f("DejaVu Sans");
        f.setPixelSize(size);
        f.setWeight(weight);
        p.setFont(f);
        p.setPen(color);
        p.drawText(x, y, value);
    }

    QString token() const {
        QFile f(QStandardPaths::writableLocation(QStandardPaths::HomeLocation)
                + "/.local/state/zero-tv/remote-token");
        if (!f.open(QIODevice::ReadOnly | QIODevice::Text)) return {};
        return QString::fromUtf8(f.readAll()).trimmed();
    }

    void notify(const QString& message) {
        notice_ = message;
        update();
    }

    void dispatch(const QString& action, const QString& value = {}) {
        if (action == "left") section_ = (section_ + nav_.size() - 1) % nav_.size();
        else if (action == "right") section_ = (section_ + 1) % nav_.size();
        else if (action == "up") focus_ = (focus_ + cards_.size() - 1) % cards_.size();
        else if (action == "down") focus_ = (focus_ + 1) % cards_.size();
        else if (action == "home") { section_ = 0; focus_ = 0; }
        else if (action == "back") { section_ = 0; notify("BACK"); }
        else if (action == "ok") openFocused();
        else if (action == "open_app") {
            if (value.compare("YouTube", Qt::CaseInsensitive) == 0) {
                QDesktopServices::openUrl(QUrl("https://www.youtube.com/tv"));
                notify("OPENING YOUTUBE IN BROWSER");
            } else if (value.compare("Media", Qt::CaseInsensitive) == 0) {
                QDesktopServices::openUrl(QUrl::fromLocalFile("/home"));
                notify("OPENING MEDIA FOLDER");
            } else {
                section_ = 2;
                notify("APP CATALOGUE IS NOT CONNECTED YET");
            }
        } else if (action == "volume_up" || action == "volume_down" || action == "mute") {
            const QString program = QStandardPaths::findExecutable("wpctl");
            if (program.isEmpty()) { notify("AUDIO CONTROL TOOL NOT FOUND"); return; }
            QStringList args;
            if (action == "mute") args = {"set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"};
            else args = {"set-volume", "@DEFAULT_AUDIO_SINK@", action == "volume_up" ? "5%+" : "5%-"};
            QProcess::startDetached(program, args);
            notify("VOLUME UPDATED");
        } else if (action == "play_pause" || action == "seek_back" || action == "seek_forward") {
            notify("MEDIA PLAYER BACKEND NOT CONNECTED");
        } else if (action == "search") {
            notify("SEARCH IS NOT AVAILABLE YET");
        }
        update();
    }

    void openFocused() {
        if (focus_ == 1) {
            QDesktopServices::openUrl(QUrl("https://www.youtube.com/tv"));
            notify("OPENING YOUTUBE IN BROWSER");
        } else if (focus_ == 2) {
            QDesktopServices::openUrl(QUrl::fromLocalFile("/home"));
            notify("OPENING MEDIA FOLDER");
        } else if (focus_ == 0) {
            notify("NOTHING TO RESUME YET");
        } else {
            section_ = 1;
            notify("DISCOVER");
        }
    }

    void sendHeartbeat() {
        const QString bearer = token();
        if (bearer.isEmpty()) return;
        QNetworkRequest request(QUrl("http://127.0.0.1:8876/api/ui/heartbeat"));
        request.setRawHeader("Authorization", QByteArray("Bearer ") + bearer.toUtf8());
        request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
        QNetworkReply* reply = network_.post(request, QByteArray("{}"));
        connect(reply, &QNetworkReply::finished, reply, &QObject::deleteLater);
    }

    void pollRemote() {
        if (remoteBusy_) return;
        const QString bearer = token();
        if (bearer.isEmpty()) return;
        QNetworkRequest request(QUrl("http://127.0.0.1:8876/api/actions/next"));
        request.setRawHeader("Authorization", QByteArray("Bearer ") + bearer.toUtf8());
        remoteBusy_ = true;
        QNetworkReply* reply = network_.get(request);
        connect(reply, &QNetworkReply::finished, this, [this, reply]() {
            remoteBusy_ = false;
            if (reply->error() == QNetworkReply::NoError) {
                const QJsonDocument doc = QJsonDocument::fromJson(reply->readAll());
                const QJsonObject root = doc.object();
                const QJsonObject item = root.value("action").toObject();
                if (!item.isEmpty()) dispatch(item.value("action").toString(),
                                               item.value("value").toString());
            }
            reply->deleteLater();
        });
    }

protected:
    void paintEvent(QPaintEvent*) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing, true);
        p.scale(width() / 1920.0, height() / 1080.0);

        if (booting_) {
            QLinearGradient intro(0, 0, 1920, 1080);
            intro.setColorAt(0.0, QColor("#10152b"));
            intro.setColorAt(0.55, QColor("#211c43"));
            intro.setColorAt(1.0, QColor("#071b27"));
            p.fillRect(0, 0, 1920, 1080, intro);
            p.setPen(Qt::NoPen);
            p.setBrush(QColor(144, 119, 255, 35));
            p.drawEllipse(610, 100, 700, 700);
            p.setBrush(QColor(80, 220, 239, 28));
            p.drawEllipse(930, 360, 500, 500);
            p.setBrush(QColor("#a88bff"));
            p.drawRoundedRect(820, 330, 116, 116, 34, 34);
            label(p, 851, 409, "Z", 72, QColor("#101426"), QFont::Black);
            label(p, 968, 405, "ZERO", 76, QColor("#ffffff"), QFont::Bold);
            label(p, 1260, 405, "TV", 76, QColor("#6de0ef"), QFont::Bold);
            label(p, 824, 488, "YOUR SCREEN. YOUR RULES.", 22, QColor("#b7c2df"), QFont::DemiBold);
            p.setBrush(QColor(255,255,255,35));
            p.drawRoundedRect(820, 570, 520, 5, 3, 3);
            p.setBrush(QColor("#8edcf0"));
            p.drawRoundedRect(820, 570, int(520 * std::clamp(bootProgress_, 0.0, 1.0)), 5, 3, 3);
            label(p, 820, 625, "INITIALIZING ENTERTAINMENT", 14, QColor("#8292b5"), QFont::DemiBold);
            return;
        }

        QLinearGradient bg(0, 0, 0, 1080);
        bg.setColorAt(0, QColor("#111a29"));
        bg.setColorAt(0.58, QColor("#090d15"));
        bg.setColorAt(1, QColor("#07090e"));
        p.fillRect(0, 0, 1920, 1080, bg);

        QLinearGradient glow(320, 250, 1500, 750);
        glow.setColorAt(0, QColor(35, 63, 101, 90 + int(pulse_ * 35)));
        glow.setColorAt(1, QColor(9, 13, 21, 0));
        p.setPen(Qt::NoPen);
        p.setBrush(glow);
        p.drawRoundedRect(320, 220, 1500, 560, 42, 42);

        p.fillRect(0, 0, 300, 1080, QColor(8, 11, 17, 246));
        label(p, 54, 91, "ZERO", 52, QColor("#f4f6fa"), QFont::Bold);
        label(p, 178, 91, "TV", 52, QColor("#83aaff"), QFont::Bold);
        label(p, 56, 125, "SMART ENTERTAINMENT", 15, QColor("#718096"), QFont::DemiBold);

        for (int i = 0; i < nav_.size(); ++i) {
            const int y = 220 + i * 78;
            if (i == section_) {
                p.setBrush(QColor("#1d2b40"));
                p.drawRoundedRect(28, y - 42, 244, 58, 12, 12);
                p.fillRect(28, y - 42, 4, 58, QColor("#7da5ff"));
            }
            label(p, 62, y, nav_[i], 25,
                  i == section_ ? QColor("#f6f8ff") : QColor("#929daf"),
                  i == section_ ? QFont::DemiBold : QFont::Normal);
        }
        label(p, 58, 968, "HDMI DISPLAY", 14, QColor("#65748a"), QFont::DemiBold);
        label(p, 58, 1000, "1920  /  1080", 16, QColor("#a8b5c9"));

        label(p, 360, 82, "YOUR SPACE  /  ZERO TV", 15, QColor("#91a3bd"), QFont::DemiBold);
        label(p, 360, 174, section_ == 0 ? "Good to see you." : nav_[section_] + ".", 54,
              QColor("#f8f9fc"), QFont::Bold);
        label(p, 360, 222, "Everything you love, in one place.", 23, QColor("#9caabd"));
        label(p, 1665, 86, QDateTime::currentDateTime().toString("HH:mm"), 42,
              QColor("#f5f7fc"), QFont::DemiBold);

        QLinearGradient heroGradient(360, 270, 1820, 570);
        heroGradient.setColorAt(0.0, QColor("#222d59"));
        heroGradient.setColorAt(0.48, QColor("#47346e"));
        heroGradient.setColorAt(1.0, QColor("#176477"));
        p.setBrush(heroGradient);
        p.setPen(QPen(QColor("#6977b8"), 1));
        p.drawRoundedRect(360, 270, 1460, 300, 24, 24);
        p.setPen(Qt::NoPen);
        p.setBrush(QColor(132, 115, 255, 58));
        p.drawEllipse(1390, 210, 390, 390);
        p.setBrush(QColor(93, 220, 239, 42));
        p.drawEllipse(1540, 310, 260, 260);
        p.setBrush(QColor(255, 119, 181, 35));
        p.drawEllipse(1210, 330, 210, 210);
        p.setBrush(QColor(255, 255, 255, 22));
        p.drawRoundedRect(1510, 318, 190, 132, 24, 24);
        label(p, 438, 350, "✦  ZERO TV  /  THE BIG SCREEN", 16, QColor("#d3d5ff"), QFont::DemiBold);
        label(p, 438, 420, "Entertainment,", 54, QColor("#ffffff"), QFont::Bold);
        label(p, 438, 482, "without the noise.", 54, QColor("#ffffff"), QFont::Bold);
        label(p, 442, 530, "Your screen. Your rules.", 22, QColor("#d2d9f5"));

        label(p, 360, 630, "PICK UP WHERE YOU LEFT OFF", 15, QColor("#91a3bd"), QFont::DemiBold);
        const int cardW = 340, cardY = 674, gap = 25;
        for (int i = 0; i < cards_.size(); ++i) {
            const int x = 360 + i * (cardW + gap);
            const bool selected = i == focus_;
            p.setBrush(selected ? QColor("#263650") : QColor("#171f2d"));
            p.setPen(QPen(selected ? QColor("#7da5ff") : QColor("#273246"), selected ? 3 : 1));
            p.drawRoundedRect(x, cardY, cardW, 230, 18, 18);
            p.setPen(Qt::NoPen);
            QLinearGradient artwork(x + 13, cardY + 13, x + cardW - 13, cardY + 137);
            artwork.setColorAt(0.0, cards_[i].color.lighter(155));
            artwork.setColorAt(1.0, cards_[i].color.darker(145));
            p.setBrush(artwork);
            p.drawRoundedRect(x + 13, cardY + 13, cardW - 26, 124, 13, 13);
            p.setPen(Qt::NoPen);
            p.setBrush(QColor(255, 255, 255, 34));
            p.drawEllipse(x + cardW - 132, cardY - 5, 145, 145);
            p.setBrush(QColor(255, 255, 255, 20));
            p.drawEllipse(x + cardW - 90, cardY + 38, 92, 92);
            p.setBrush(QColor(8, 12, 24, 65));
            p.drawRoundedRect(x + 28, cardY + 29, 86, 86, 20, 20);
            if (i == 1) {
                QPolygon play; play << QPoint(x + 58, cardY + 49) << QPoint(x + 58, cardY + 96) << QPoint(x + 94, cardY + 72);
                p.setBrush(QColor("#ffffff")); p.drawPolygon(play);
            } else if (i == 2) {
                p.setBrush(QColor("#d8f6ff")); p.drawRoundedRect(x + 48, cardY + 53, 48, 34, 7, 7);
                p.setBrush(QColor("#9de8ef")); p.drawRoundedRect(x + 48, cardY + 47, 22, 10, 4, 4);
            } else if (i == 3) {
                p.setPen(QPen(QColor("#ffffff"), 5, Qt::SolidLine, Qt::RoundCap));
                p.drawLine(x + 71, cardY + 47, x + 71, cardY + 99);
                p.drawLine(x + 45, cardY + 73, x + 97, cardY + 73);
                p.setPen(Qt::NoPen);
            } else {
                p.setBrush(QColor("#ffffff")); p.drawEllipse(x + 56, cardY + 58, 31, 31);
                p.setBrush(QColor(255,255,255,90)); p.drawEllipse(x + 94, cardY + 35, 13, 13);
            }
            p.fillRect(x + 128, cardY + 35, 3, 70, QColor(255, 255, 255, 155));
            label(p, x + 148, cardY + 83, cards_[i].tag, 15, QColor("#ffffff"), QFont::DemiBold);
            label(p, x + 22, cardY + 177, cards_[i].title, 19, QColor("#f5f7fb"), QFont::DemiBold);
            label(p, x + 22, cardY + 207, cards_[i].subtitle, 14, QColor("#9baabd"));
        }
        p.setPen(QColor("#77869d"));
        label(p, 360, 1030, "←  →  Sections     ↑  ↓  Select     ENTER  Open     ESC  Exit",
              15, QColor("#77869d"));
        label(p, 1500, 1030, notice_, 13, QColor("#91a3bd"), QFont::DemiBold);
        p.end();
    }

    void keyPressEvent(QKeyEvent* e) override {
        switch (e->key()) {
        case Qt::Key_Escape: close(); return;
        case Qt::Key_Left: dispatch("left"); return;
        case Qt::Key_Right: dispatch("right"); return;
        case Qt::Key_Up: dispatch("up"); return;
        case Qt::Key_Down: dispatch("down"); return;
        case Qt::Key_Return:
        case Qt::Key_Enter: dispatch("ok"); return;
        default: QWidget::keyPressEvent(e); return;
        }
    }

public:
    ZeroTV() {
        setWindowTitle("ZERO TV");
        setWindowFlags(Qt::Window | Qt::FramelessWindowHint);
        setFocusPolicy(Qt::StrongFocus);
        setAttribute(Qt::WA_OpaquePaintEvent);
        resize(1920, 1080);
        pollTimer_.setInterval(500);
        connect(&pollTimer_, &QTimer::timeout, this, [this]() { pollRemote(); });
        pollTimer_.start();
        QTimer* heartbeat = new QTimer(this);
        connect(heartbeat, &QTimer::timeout, this, [this]() { sendHeartbeat(); });
        heartbeat->start(2000);
        sendHeartbeat();
        QTimer* animation = new QTimer(this);
        connect(animation, &QTimer::timeout, this, [this]() {
            if (booting_) { bootProgress_ += 0.025; if (bootProgress_ >= 1.0) booting_ = false; }
            pulse_ += pulseForward_ ? 0.018 : -0.018;
            if (pulse_ >= 1.0) pulseForward_ = false;
            if (pulse_ <= 0.0) pulseForward_ = true;
            update();
        });
        animation->start(50);
    }
};

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    ZeroTV window;
    window.showFullScreen();
    window.setFocus();
    return app.exec();
}
