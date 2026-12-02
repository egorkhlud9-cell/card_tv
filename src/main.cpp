// ZERO TV 0.4 - Google-TV-style interface for Cardputer Zero Lite.
// Qt6 Widgets + QPainter (raster). Repaints only while something moves.
#include <QApplication>
#include <QDateTime>
#include <QDir>
#include <QDirIterator>
#include <QElapsedTimer>
#include <QFile>
#include <QFileInfo>
#include <QFontMetrics>
#include <QHash>
#include <QHostAddress>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QLinearGradient>
#include <QLocalSocket>
#include <QLocale>
#include <QNetworkAccessManager>
#include <QNetworkInterface>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QPainter>
#include <QPainterPath>
#include <QProcess>
#include <QRadialGradient>
#include <QSet>
#include <QStandardPaths>
#include <QStorageInfo>
#include <QTimer>
#include <QWidget>
#include <algorithm>
#include <cmath>

namespace {

constexpr int kW = 1920, kH = 1080;
constexpr int kRowH = 330, kStep = 368, kRowTop = 590;
const char* const kVersion = "0.4.0";
const QStringList kTabs{"Search", "Home", "Apps", "Library", "Settings"};

struct Item {
    QString title, subtitle, tag, desc, kind, path, action;
    bool empty = false;
};
struct Row { QString title; QList<Item> items; };

QString stateDir() {
    return QStandardPaths::writableLocation(QStandardPaths::HomeLocation) + "/.local/state/zero-tv";
}

QPair<QColor, QColor> paletteFor(const QString& key) {
    static const QList<QPair<QColor, QColor>> pal = {
        {QColor("#3b2a8c"), QColor("#1fa2c4")}, {QColor("#8c2a5e"), QColor("#e0603a")},
        {QColor("#1b6b5a"), QColor("#2ab07f")}, {QColor("#2a4a9c"), QColor("#7a3fd0")},
        {QColor("#7a5a1a"), QColor("#d09a2a")}, {QColor("#2a6b8c"), QColor("#3fd0c0")},
        {QColor("#8c2a2a"), QColor("#d0507a")}, {QColor("#3a3a8c"), QColor("#5a7ae0")}};
    return pal.at(int(qHash(key) % size_t(pal.size())));
}

QFont uiFont(int px, QFont::Weight w) {
    static QHash<int, QFont> cache;
    const int key = px * 1000 + int(w);
    auto it = cache.find(key);
    if (it == cache.end()) {
        QFont f("DejaVu Sans");
        f.setPixelSize(px);
        f.setWeight(w);
        it = cache.insert(key, f);
    }
    return it.value();
}

void txt(QPainter& p, const QRectF& r, const QString& s, int px, const QColor& c,
         QFont::Weight w = QFont::Normal, int flags = Qt::AlignLeft | Qt::AlignVCenter) {
    const QFont f = uiFont(px, w);
    p.setFont(f);
    p.setPen(c);
    p.drawText(r, flags, QFontMetrics(f).elidedText(s, Qt::ElideRight, int(r.width())));
}

void txtWrap(QPainter& p, const QRectF& r, const QString& s, int px, const QColor& c) {
    p.setFont(uiFont(px, QFont::Normal));
    p.setPen(c);
    p.drawText(r, Qt::AlignLeft | Qt::AlignTop | Qt::TextWordWrap, s);
}

void logoMark(QPainter& p, const QRectF& r) {
    QLinearGradient g(r.topLeft(), r.bottomRight());
    g.setColorAt(0, QColor("#8b6cff"));
    g.setColorAt(1, QColor("#2fd5e6"));
    p.setPen(Qt::NoPen);
    p.setBrush(g);
    p.drawRoundedRect(r, r.width() * 0.28, r.width() * 0.28);
    const qreal m = r.width() * 0.27;
    QPainterPath z;
    z.moveTo(r.left() + m, r.top() + m);
    z.lineTo(r.right() - m, r.top() + m);
    z.lineTo(r.left() + m, r.bottom() - m);
    z.lineTo(r.right() - m, r.bottom() - m);
    p.setBrush(Qt::NoBrush);
    p.setPen(QPen(Qt::white, r.width() * 0.10, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.drawPath(z);
}

Item mk(const QString& title, const QString& subtitle, const QString& tag, const QString& desc,
        const QString& kind, const QString& action = {}, const QString& path = {}) {
    Item i;
    i.title = title; i.subtitle = subtitle; i.tag = tag; i.desc = desc;
    i.kind = kind; i.action = action; i.path = path;
    return i;
}

Item emptyItem(const QString& title, const QString& hint) {
    Item i;
    i.title = title; i.desc = hint; i.kind = "empty"; i.empty = true;
    return i;
}

}  // namespace

class ZeroTV final : public QWidget {
    int page_ = 1;
    bool topFocused_ = false;
    int row_ = 0;
    QList<int> cols_;
    QList<qreal> rowX_, rowXT_;
    qreal scrollY_ = 0, scrollYT_ = 0;
    QList<Row> rows_;
    bool booting_ = true;
    QElapsedTimer bootClock_;
    QString toast_;
    QTimer toastTimer_, animTimer_, pollTimer_, statusTimer_;
    QNetworkAccessManager network_;
    bool remoteBusy_ = false;
    QProcess* player_ = nullptr;
    QList<Item> library_;
    qint64 libraryStamp_ = 0;
    QString query_;
    QString ipStr_ = "Not connected", volStr_ = "...", memStr_ = "...", storStr_ = "...";
    bool paired_ = false;

    // ---------- data ----------
    QString token() const {
        QFile f(stateDir() + "/remote-token");
        if (!f.open(QIODevice::ReadOnly | QIODevice::Text)) return {};
        return QString::fromUtf8(f.readAll()).trimmed();
    }

    void ensureLibrary() {
        const qint64 now = QDateTime::currentSecsSinceEpoch();
        if (libraryStamp_ != 0 && now - libraryStamp_ < 30) return;
        libraryStamp_ = now;
        const QString home = QDir::homePath();
        const QString user = qEnvironmentVariable("USER");
        QStringList roots{home + "/Videos", home + "/Movies", home + "/Downloads"};
        const QStringList bases{"/media/" + user, "/run/media/" + user};
        for (const QString& base : bases) {
            const QDir d(base);
            for (const QString& e : d.entryList(QDir::Dirs | QDir::NoDotAndDotDot)) roots << d.filePath(e);
        }
        static const QStringList filters{"*.mp4", "*.mkv", "*.avi", "*.mov", "*.webm", "*.m4v",
                                         "*.ts", "*.mpg", "*.mpeg", "*.MP4", "*.MKV", "*.AVI"};
        QList<QFileInfo> files;
        QSet<QString> seen;
        for (const QString& root : roots) {
            if (!QDir(root).exists()) continue;
            QDirIterator it(root, filters, QDir::Files | QDir::Readable, QDirIterator::Subdirectories);
            while (it.hasNext() && files.size() < 400) {
                it.next();
                const QFileInfo fi = it.fileInfo();
                const QString key = fi.canonicalFilePath();
                if (seen.contains(key)) continue;
                seen.insert(key);
                files << fi;
            }
        }
        std::sort(files.begin(), files.end(), [](const QFileInfo& a, const QFileInfo& b) {
            return a.lastModified() > b.lastModified();
        });
        library_.clear();
        for (const QFileInfo& fi : files) {
            library_ << mk(fi.completeBaseName(),
                           QLocale().formattedDataSize(fi.size()) + "  -  " + fi.suffix().toUpper(),
                           fi.suffix().toUpper(), fi.absoluteFilePath(), "video", {}, fi.absoluteFilePath());
        }
    }

    QList<Item> videoItems(int limit) const {
        QList<Item> out;
        for (const Item& i : library_) { if (out.size() >= limit) break; out << i; }
        return out;
    }

    QList<Item> appItems() const {
        struct Def { const char* name; const char* exe; const char* desc; };
        static const Def defs[] = {
            {"Files", "pcmanfm", "Browse files and drives"},
            {"Web browser", "chromium", "Open websites in a window"},
            {"Terminal", "lxterminal", "Command line"}};
        QList<Item> out;
        for (const Def& d : defs) {
            const QString exe = QStandardPaths::findExecutable(d.exe);
            if (!exe.isEmpty()) out << mk(d.name, "Installed app", "APP", d.desc, "app", {}, exe);
        }
        return out;
    }

    QList<Item> continueItems() const {
        QFile f(stateDir() + "/history.json");
        QList<Item> out;
        if (!f.open(QIODevice::ReadOnly)) return out;
        const QJsonArray arr = QJsonDocument::fromJson(f.readAll()).array();
        for (const QJsonValue& v : arr) {
            const QString path = v.toObject().value("path").toString();
            const QFileInfo fi(path);
            if (!fi.exists()) continue;
            out << mk(fi.completeBaseName(), "Resume where you left off", fi.suffix().toUpper(),
                      path, "video", {}, path);
            if (out.size() >= 10) break;
        }
        return out;
    }

    void rememberPlayed(const QString& path) {
        QDir().mkpath(stateDir());
        QFile f(stateDir() + "/history.json");
        QJsonArray arr;
        if (f.open(QIODevice::ReadOnly)) arr = QJsonDocument::fromJson(f.readAll()).array();
        f.close();
        QJsonArray next;
        QJsonObject head;
        head["path"] = path;
        head["time"] = QDateTime::currentSecsSinceEpoch();
        next.append(head);
        for (const QJsonValue& v : arr) {
            if (v.toObject().value("path").toString() == path) continue;
            if (next.size() >= 20) break;
            next.append(v);
        }
        if (f.open(QIODevice::WriteOnly | QIODevice::Truncate)) {
            f.write(QJsonDocument(next).toJson(QJsonDocument::Compact));
            f.setPermissions(QFile::ReadOwner | QFile::WriteOwner);
        }
    }

    void refreshSystem() {
        QString ip;
        for (const QHostAddress& a : QNetworkInterface::allAddresses()) {
            if (a.protocol() == QAbstractSocket::IPv4Protocol && !a.isLoopback()) { ip = a.toString(); break; }
        }
        ipStr_ = ip.isEmpty() ? "Not connected" : ip;
        paired_ = !token().isEmpty();
        QFile m("/proc/meminfo");
        qint64 total = 0, avail = 0;
        if (m.open(QIODevice::ReadOnly | QIODevice::Text)) {
            while (!m.atEnd()) {
                const QString line = QString::fromUtf8(m.readLine());
                const QStringList parts = line.split(' ', Qt::SkipEmptyParts);
                if (parts.size() < 2) continue;
                if (parts[0] == "MemTotal:") total = parts[1].toLongLong() / 1024;
                if (parts[0] == "MemAvailable:") avail = parts[1].toLongLong() / 1024;
            }
        }
        memStr_ = QString("%1 MB free of %2 MB").arg(avail).arg(total);
        const QStorageInfo s = QStorageInfo::root();
        storStr_ = QLocale().formattedDataSize(s.bytesAvailable()) + " free of " +
                   QLocale().formattedDataSize(s.bytesTotal());
        refreshVolume();
    }

    void refreshVolume() {
        const QString wp = QStandardPaths::findExecutable("wpctl");
        if (wp.isEmpty()) { volStr_ = "Audio control not found"; return; }
        auto* proc = new QProcess(this);
        connect(proc, &QProcess::errorOccurred, proc, &QObject::deleteLater);
        connect(proc, &QProcess::finished, this, [this, proc](int, QProcess::ExitStatus) {
            const QString out = QString::fromUtf8(proc->readAllStandardOutput()).trimmed();
            const QStringList parts = out.split(' ', Qt::SkipEmptyParts);
            if (parts.size() >= 2) {
                volStr_ = QString::number(int(std::lround(parts[1].toDouble() * 100))) + "%" +
                          (out.contains("MUTED") ? "  (muted)" : "");
            } else {
                volStr_ = "Unavailable";
            }
            proc->deleteLater();
            if (page_ == 4) { buildRows(true); update(); }
        });
        proc->start(wp, {"get-volume", "@DEFAULT_AUDIO_SINK@"});
    }

    // ---------- pages ----------
    void buildRows(bool keepFocus) {
        QList<Row> next;
        if (page_ == 0) {
            QList<Item> res;
            if (!query_.trimmed().isEmpty()) {
                for (const Item& i : appItems() + library_)
                    if (i.title.contains(query_, Qt::CaseInsensitive)) res << i;
                next << Row{res.isEmpty() ? "No results for \"" + query_ + "\"" : "Results for \"" + query_ + "\"",
                            res.isEmpty() ? QList<Item>{emptyItem("Nothing found", "Try another word from your phone")} : res};
            } else {
                next << Row{"Search", {emptyItem("Search from your phone", "Open the remote on your phone and use Search")}};
            }
        } else if (page_ == 1) {
            const QList<Item> cont = continueItems();
            next << Row{"Continue watching", cont.isEmpty()
                ? QList<Item>{emptyItem("Nothing to resume yet", "Play a video from Library and it will appear here")} : cont};
            const QList<Item> apps = appItems();
            next << Row{"Apps", apps.isEmpty()
                ? QList<Item>{emptyItem("No apps found", "Installed apps appear here")} : apps};
            const QList<Item> vids = videoItems(12);
            next << Row{"From your library", vids.isEmpty()
                ? QList<Item>{emptyItem("No videos yet", "Put videos in ~/Videos or plug in a USB drive")} : vids};
        } else if (page_ == 2) {
            const QList<Item> apps = appItems();
            next << Row{"Installed apps", apps.isEmpty()
                ? QList<Item>{emptyItem("No apps found", "Nothing launchable is installed")} : apps};
            next << Row{"Coming soon", {
                mk("YouTube", "Not available yet", "SOON", "Native YouTube support is not built yet.", "soon"),
                mk("Web apps", "Not available yet", "SOON", "Web app support is not built yet.", "soon"),
                mk("Cast from phone", "Not available yet", "SOON", "Link and file sending from the phone is planned.", "soon")}};
        } else if (page_ == 3) {
            const QList<Item> recent = videoItems(12);
            next << Row{"Recently added", recent.isEmpty()
                ? QList<Item>{emptyItem("No videos found", "Looked in ~/Videos, ~/Movies, ~/Downloads and USB drives")} : recent};
            if (library_.size() > 12) next << Row{"All videos", videoItems(120)};
        } else {
            const QString url = "http://" + ipStr_ + ":8876";
            next << Row{"This device", {
                mk("Network", ipStr_, "NETWORK", "Local address. Phone remote: " + url, "setting", "net"),
                mk("Sound", volStr_, "SOUND", "Press OK to mute or unmute the default output.", "setting", "sound"),
                mk("Phone remote", paired_ ? "Paired" : "Not paired", "REMOTE",
                   paired_ ? "A phone is paired. Open " + url : "Open " + url + " on your phone to pair.", "setting", "remote"),
                mk("Storage", storStr_, "STORAGE", "System drive space.", "setting", "storage"),
                mk("Memory", memStr_, "MEMORY", "Available RAM right now.", "setting", "memory"),
                mk("About", QString("ZERO TV ") + kVersion, "INFO",
                   QString("ZERO TV ") + kVersion + ", Qt " + qVersion(), "setting", "about")}};
        }
        rows_ = next;
        const int n = int(rows_.size());
        if (keepFocus) {
            cols_.resize(n);
            for (int i = 0; i < n; ++i) cols_[i] = std::clamp(cols_[i], 0, int(rows_[i].items.size()) - 1);
            row_ = std::clamp(row_, 0, n - 1);
            rowX_.resize(n);
            rowXT_.resize(n);
        } else {
            row_ = 0;
            cols_ = QList<int>(n, 0);
            rowX_ = QList<qreal>(n, 0);
            rowXT_ = QList<qreal>(n, 0);
            scrollY_ = scrollYT_ = 0;
        }
    }

    void enterPage() {
        if (page_ == 3 || page_ == 1 || page_ == 0) ensureLibrary();
        if (page_ == 4) refreshSystem();
        buildRows(false);
    }

    Item focusedItem() const {
        if (rows_.isEmpty()) return {};
        const int r = topFocused_ ? 0 : std::clamp(row_, 0, int(rows_.size()) - 1);
        const Row& row = rows_.at(r);
        if (row.items.isEmpty()) return {};
        const int c = topFocused_ ? 0 : std::clamp(cols_.value(r), 0, int(row.items.size()) - 1);
        return row.items.at(c);
    }

    // ---------- actions ----------
    void notify(const QString& message) {
        toast_ = message;
        toastTimer_.start(2800);
        update();
    }

    void kick() {
        if (!animTimer_.isActive()) animTimer_.start(33);
    }

    void updateTargets() {
        scrollYT_ = topFocused_ ? 0 : qreal(row_) * kRowH;
        for (int r = 0; r < rowXT_.size(); ++r) rowXT_[r] = qreal(std::max(0, cols_[r] - 3)) * kStep;
        kick();
    }

    void wpctl(const QStringList& args) {
        const QString program = QStandardPaths::findExecutable("wpctl");
        if (program.isEmpty()) { notify("Audio control is not available"); return; }
        QProcess::startDetached(program, args);
        QTimer::singleShot(400, this, [this]() { refreshVolume(); });
    }

    void mpvCommand(const QJsonArray& cmd) {
        auto* s = new QLocalSocket(this);
        connect(s, &QLocalSocket::connected, this, [s, cmd]() {
            QJsonObject o;
            o["command"] = cmd;
            s->write(QJsonDocument(o).toJson(QJsonDocument::Compact) + "\n");
            s->flush();
            s->disconnectFromServer();
        });
        connect(s, &QLocalSocket::disconnected, s, &QObject::deleteLater);
        connect(s, &QLocalSocket::errorOccurred, s, &QObject::deleteLater);
        s->connectToServer(QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation) + "/zero-tv-mpv.sock");
    }

    void playFile(const QString& path) {
        if (player_) return;
        const QString mpv = QStandardPaths::findExecutable("mpv");
        if (mpv.isEmpty()) { notify("Player missing: sudo apt install mpv"); return; }
        QDir().mkpath(stateDir() + "/watch_later");
        rememberPlayed(path);
        player_ = new QProcess(this);
        connect(player_, &QProcess::errorOccurred, this, [this](QProcess::ProcessError e) {
            if (e == QProcess::FailedToStart) { notify("Could not start the player"); playerGone(); }
        });
        connect(player_, &QProcess::finished, this, [this](int, QProcess::ExitStatus) { playerGone(); });
        player_->start(mpv, {"--fs", "--no-terminal", "--osd-level=1", "--save-position-on-quit",
                             "--watch-later-dir=" + stateDir() + "/watch_later",
                             "--input-ipc-server=" + QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation) + "/zero-tv-mpv.sock",
                             "--hwdec=auto-safe", path});
        animTimer_.stop();
        hide();
    }

    void playerGone() {
        if (!player_) return;
        player_->deleteLater();
        player_ = nullptr;
        buildRows(true);
        showFullScreen();
        activateWindow();
        update();
    }

    void playerAction(const QString& a) {
        if (a == "ok" || a == "play_pause") mpvCommand({"cycle", "pause"});
        else if (a == "left" || a == "seek_back") mpvCommand({"seek", -10});
        else if (a == "right" || a == "seek_forward") mpvCommand({"seek", 10});
        else if (a == "back" || a == "home") mpvCommand({"quit"});
        else if (a == "up" || a == "volume_up") wpctl({"set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"});
        else if (a == "down" || a == "volume_down") wpctl({"set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"});
        else if (a == "mute") wpctl({"set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"});
    }

    void activate(const Item& it) {
        if (it.empty) { notify(it.desc); return; }
        if (it.kind == "video") playFile(it.path);
        else if (it.kind == "app") notify(QProcess::startDetached(it.path, {}) ? "Opening " + it.title : "Could not start " + it.title);
        else if (it.kind == "soon") notify(it.title + " is not available yet");
        else if (it.action == "sound") wpctl({"set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"});
        else notify(it.desc);
    }

    void dispatch(const QString& a, const QString& value = {}) {
        if (player_) { playerAction(a); return; }
        if (a == "home") {
            page_ = 1; topFocused_ = false; enterPage();
        } else if (a == "back") {
            if (!topFocused_) topFocused_ = true;
            else if (page_ != 1) { page_ = 1; enterPage(); }
            else notify("You are on Home");
        } else if (a == "up") {
            if (!topFocused_) { if (row_ > 0) --row_; else topFocused_ = true; }
        } else if (a == "down") {
            if (topFocused_) topFocused_ = false;
            else if (row_ + 1 < rows_.size()) ++row_;
        } else if (a == "left" || a == "right") {
            const int d = a == "right" ? 1 : -1;
            if (topFocused_) {
                const int np = std::clamp(page_ + d, 0, int(kTabs.size()) - 1);
                if (np != page_) { page_ = np; enterPage(); }
            } else if (!rows_.isEmpty()) {
                cols_[row_] = std::clamp(cols_[row_] + d, 0, int(rows_[row_].items.size()) - 1);
            }
        } else if (a == "ok") {
            if (topFocused_) topFocused_ = false; else activate(focusedItem());
        } else if (a == "open_app") {
            const QString v = value.toLower();
            page_ = (v == "media" || v == "library") ? 3 : 2;
            topFocused_ = false;
            enterPage();
            if (v == "youtube") notify("YouTube is not available yet");
        } else if (a == "volume_up") wpctl({"set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"});
        else if (a == "volume_down") wpctl({"set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"});
        else if (a == "mute") wpctl({"set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"});
        else if (a == "play_pause" || a == "seek_back" || a == "seek_forward") notify("Nothing is playing");
        else if (a == "search") {
            query_ = value; page_ = 0; topFocused_ = false; enterPage();
            notify("Search: " + value);
        }
        updateTargets();
        update();
    }

    // ---------- phone remote ----------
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
                const QJsonObject item = QJsonDocument::fromJson(reply->readAll()).object().value("action").toObject();
                if (!item.isEmpty()) dispatch(item.value("action").toString(), item.value("value").toString());
            }
            reply->deleteLater();
        });
    }

    void tick() {
        bool moving = false;
        auto ease = [&moving](qreal& cur, qreal target) {
            const qreal d = target - cur;
            if (std::abs(d) < 0.6) cur = target; else { cur += d * 0.3; moving = true; }
        };
        ease(scrollY_, scrollYT_);
        for (int i = 0; i < rowX_.size(); ++i) ease(rowX_[i], rowXT_[i]);
        if (booting_) {
            if (bootClock_.elapsed() >= 1600) booting_ = false;
            moving = true;
        }
        if (!moving) animTimer_.stop();
        update();
    }

    // ---------- painting ----------
    void drawCard(QPainter& p, const QRectF& r, const Item& it, bool focused, int dim) {
        p.save();
        if (focused) { p.translate(r.center()); p.scale(1.07, 1.07); p.translate(-r.center()); }
        p.setPen(Qt::NoPen);
        if (it.empty) {
            p.setPen(QPen(QColor(255, 255, 255, 80), 2, Qt::DashLine));
            p.setBrush(QColor(255, 255, 255, 14));
            p.drawRoundedRect(r, 18, 18);
            txt(p, r.adjusted(20, 0, -20, 0), it.title, 24, QColor("#c9d0e2"), QFont::DemiBold, Qt::AlignCenter);
        } else {
            const auto pal = paletteFor(it.title);
            QLinearGradient g(r.topLeft(), r.bottomRight());
            g.setColorAt(0, pal.first);
            g.setColorAt(1, pal.second);
            p.setBrush(g);
            p.drawRoundedRect(r, 18, 18);
            p.setBrush(QColor(255, 255, 255, 30));
            p.drawEllipse(QPointF(r.right() - 40, r.top() + 10), 95, 95);
            if (it.kind == "video") {
                QPolygonF tri;
                const QPointF c = r.center();
                tri << QPointF(c.x() - 18, c.y() - 28) << QPointF(c.x() - 18, c.y() + 28) << QPointF(c.x() + 30, c.y());
                p.setBrush(QColor(255, 255, 255, 235));
                p.drawPolygon(tri);
            } else {
                txt(p, r, it.title.left(1).toUpper(), 92, QColor(255, 255, 255, 225), QFont::Bold, Qt::AlignCenter);
            }
            if (!it.tag.isEmpty()) {
                const int tw = QFontMetrics(uiFont(13, QFont::Bold)).horizontalAdvance(it.tag) + 20;
                p.setBrush(QColor(0, 0, 0, 110));
                p.drawRoundedRect(QRectF(r.left() + 14, r.top() + 14, tw, 26), 13, 13);
                txt(p, QRectF(r.left() + 14, r.top() + 14, tw, 26), it.tag, 13, QColor("#ffffff"), QFont::Bold, Qt::AlignCenter);
            }
        }
        if (dim > 0) {
            p.setPen(Qt::NoPen);
            p.setBrush(QColor(5, 6, 10, dim));
            p.drawRoundedRect(r, 18, 18);
        }
        if (focused) {
            p.setBrush(Qt::NoBrush);
            p.setPen(QPen(Qt::white, 4));
            p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 20, 20);
        }
        if (!it.empty) {
            txt(p, QRectF(r.left(), r.bottom() + 10, r.width(), 34), it.title, 24,
                focused ? QColor("#ffffff") : QColor("#cfd5e6"), QFont::DemiBold);
            txt(p, QRectF(r.left(), r.bottom() + 44, r.width(), 28), it.subtitle, 18, QColor("#8892a8"));
        }
        p.restore();
    }

    void paintBoot(QPainter& p) {
        QLinearGradient g(0, 0, kW, kH);
        g.setColorAt(0, QColor("#0d1020"));
        g.setColorAt(1, QColor("#06151f"));
        p.fillRect(0, 0, kW, kH, g);
        const qreal t = std::min<qreal>(1.0, bootClock_.elapsed() / 1500.0);
        logoMark(p, QRectF(900, 360, 120, 120));
        txt(p, QRectF(560, 500, 800, 100), "ZERO TV", 76, QColor("#ffffff"), QFont::Bold, Qt::AlignCenter);
        p.setPen(Qt::NoPen);
        p.setBrush(QColor(255, 255, 255, 40));
        p.drawRoundedRect(QRectF(780, 650, 360, 6), 3, 3);
        p.setBrush(QColor("#7fe3f2"));
        p.drawRoundedRect(QRectF(780, 650, 360 * t, 6), 3, 3);
    }

    void paintTopBar(QPainter& p) {
        QLinearGradient g(0, 0, 0, 130);
        g.setColorAt(0, QColor(8, 10, 15, 245));
        g.setColorAt(1, QColor(8, 10, 15, 0));
        p.fillRect(0, 0, kW, 130, g);
        logoMark(p, QRectF(90, 26, 48, 48));
        txt(p, QRectF(152, 26, 300, 48), "ZERO TV", 30, QColor("#ffffff"), QFont::Bold);
        int x = 560;
        for (int i = 0; i < kTabs.size(); ++i) {
            const QFont f = uiFont(22, QFont::DemiBold);
            const int w = QFontMetrics(f).horizontalAdvance(kTabs[i]) + 56 + (i == 0 ? 34 : 0);
            const bool active = i == page_;
            const QRectF r(x, 24, w, 52);
            p.setPen(Qt::NoPen);
            if (active && topFocused_) p.setBrush(QColor("#ffffff"));
            else if (active) p.setBrush(QColor(255, 255, 255, 40));
            else p.setBrush(Qt::NoBrush);
            p.drawRoundedRect(r, 26, 26);
            const QColor fg = (active && topFocused_) ? QColor("#10131c") : active ? QColor("#ffffff") : QColor("#9aa4ba");
            if (i == 0) {
                p.setBrush(Qt::NoBrush);
                p.setPen(QPen(fg, 3));
                p.drawEllipse(QPointF(x + 30, 48), 8, 8);
                p.drawLine(QPointF(x + 36, 54), QPointF(x + 42, 60));
                txt(p, QRectF(x + 54, 24, w - 60, 52), kTabs[i], 22, fg, QFont::DemiBold);
            } else {
                txt(p, r, kTabs[i], 22, fg, QFont::DemiBold, Qt::AlignCenter);
            }
            x += w + 12;
        }
        txt(p, QRectF(1640, 22, 190, 56), QDateTime::currentDateTime().toString("HH:mm"), 36, QColor("#ffffff"), QFont::DemiBold, Qt::AlignRight | Qt::AlignVCenter);
        p.setPen(Qt::NoPen);
        p.setBrush(ipStr_ == "Not connected" ? QColor("#6b7488") : QColor("#58e0a0"));
        p.drawEllipse(QPointF(1600, 38), 6, 6);
        p.setBrush(paired_ ? QColor("#58e0a0") : QColor("#6b7488"));
        p.drawEllipse(QPointF(1600, 62), 6, 6);
    }

    void paintHero(QPainter& p, const Item& it) {
        const auto pal = paletteFor(it.empty || it.title.isEmpty() ? "ZERO TV" : it.title);
        QRadialGradient wash(QPointF(1450, 300), 900);
        QColor c = pal.second;
        c.setAlpha(110);
        wash.setColorAt(0, c);
        c.setAlpha(0);
        wash.setColorAt(1, c);
        p.fillRect(0, 0, kW, 600, wash);
        // poster
        const QRectF art(1110, 125, 730, 380);
        QLinearGradient g(art.topLeft(), art.bottomRight());
        g.setColorAt(0, pal.first);
        g.setColorAt(1, pal.second);
        p.setPen(Qt::NoPen);
        p.setBrush(g);
        p.drawRoundedRect(art, 28, 28);
        p.setBrush(QColor(255, 255, 255, 28));
        p.drawEllipse(QPointF(art.right() - 120, art.top() + 60), 200, 200);
        p.drawEllipse(QPointF(art.left() + 160, art.bottom() - 30), 130, 130);
        if (!it.empty && it.kind == "video") {
            QPolygonF tri;
            const QPointF m = art.center();
            tri << QPointF(m.x() - 36, m.y() - 56) << QPointF(m.x() - 36, m.y() + 56) << QPointF(m.x() + 60, m.y());
            p.setBrush(QColor(255, 255, 255, 235));
            p.drawPolygon(tri);
        } else if (!it.empty) {
            txt(p, art, it.title.left(1).toUpper(), 190, QColor(255, 255, 255, 215), QFont::Bold, Qt::AlignCenter);
        }
        // text
        if (it.empty) {
            txt(p, QRectF(90, 190, 960, 100), it.title.isEmpty() ? "ZERO TV" : it.title, 64, QColor("#ffffff"), QFont::Bold);
            txtWrap(p, QRectF(90, 300, 900, 120), it.desc, 26, QColor("#aab3c9"));
            return;
        }
        if (!it.tag.isEmpty()) {
            const int tw = QFontMetrics(uiFont(16, QFont::Bold)).horizontalAdvance(it.tag) + 28;
            p.setPen(Qt::NoPen);
            p.setBrush(QColor(255, 255, 255, 34));
            p.drawRoundedRect(QRectF(90, 150, tw, 32), 16, 16);
            txt(p, QRectF(90, 150, tw, 32), it.tag, 16, QColor("#e8ecf8"), QFont::Bold, Qt::AlignCenter);
        }
        txt(p, QRectF(90, 196, 960, 96), it.title, 70, QColor("#ffffff"), QFont::Bold);
        txt(p, QRectF(90, 296, 960, 40), it.subtitle, 28, QColor("#c4cbe0"));
        txtWrap(p, QRectF(90, 346, 900, 90), it.desc, 21, QColor("#8f9ab4"));
        QString label = "Open";
        if (it.kind == "video") label = "Play";
        else if (it.kind == "soon") label = "Coming soon";
        else if (it.kind == "setting") label = "Details";
        const int bw = QFontMetrics(uiFont(24, QFont::Bold)).horizontalAdvance(label) + 70;
        p.setPen(Qt::NoPen);
        p.setBrush(it.kind == "soon" ? QColor(255, 255, 255, 50) : QColor("#ffffff"));
        p.drawRoundedRect(QRectF(90, 462, bw, 58), 29, 29);
        txt(p, QRectF(90, 462, bw, 58), label, 24, it.kind == "soon" ? QColor("#d5dae8") : QColor("#10131c"), QFont::Bold, Qt::AlignCenter);
    }

    void paintRows(QPainter& p) {
        p.save();
        p.setClipRect(0, 560, kW, kH - 560);
        for (int r = 0; r < rows_.size(); ++r) {
            const qreal y = kRowTop + qreal(r) * kRowH - scrollY_;
            if (y > kH || y < -kRowH) continue;
            txt(p, QRectF(90, y - 6, 900, 36), rows_[r].title, 26, QColor("#e6eaf5"), QFont::Bold);
            const bool rowFocused = !topFocused_ && r == row_;
            const auto& items = rows_[r].items;
            for (int i = 0; i < items.size(); ++i) {
                const qreal x = 90 + qreal(i) * kStep - rowX_.value(r);
                if (x > kW || x < -380) continue;
                const bool focused = rowFocused && i == cols_.value(r);
                drawCard(p, QRectF(x, y + 40, 340, 191), items[i], focused, rowFocused ? (focused ? 0 : 55) : 120);
            }
        }
        p.restore();
    }

    void paintToast(QPainter& p) {
        if (toast_.isEmpty()) return;
        const int w = QFontMetrics(uiFont(24, QFont::DemiBold)).horizontalAdvance(toast_) + 70;
        const QRectF r((kW - w) / 2.0, 520, w, 62);
        p.setPen(QPen(QColor(255, 255, 255, 60), 1));
        p.setBrush(QColor(22, 26, 38, 242));
        p.drawRoundedRect(r, 31, 31);
        txt(p, r, toast_, 24, QColor("#ffffff"), QFont::DemiBold, Qt::AlignCenter);
    }

protected:
    void paintEvent(QPaintEvent*) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing, !animTimer_.isActive());
        p.setRenderHint(QPainter::TextAntialiasing, true);
        p.scale(width() / double(kW), height() / double(kH));
        if (booting_) { paintBoot(p); return; }
        QLinearGradient bg(0, 0, 0, kH);
        bg.setColorAt(0, QColor("#10141e"));
        bg.setColorAt(1, QColor("#07080c"));
        p.fillRect(0, 0, kW, kH, bg);
        paintHero(p, focusedItem());
        paintRows(p);
        paintTopBar(p);
        paintToast(p);
    }

    void keyPressEvent(QKeyEvent* e) override {
        switch (e->key()) {
        case Qt::Key_Escape: case Qt::Key_Backspace: dispatch("back"); return;
        case Qt::Key_Home: dispatch("home"); return;
        case Qt::Key_Left: dispatch("left"); return;
        case Qt::Key_Right: dispatch("right"); return;
        case Qt::Key_Up: dispatch("up"); return;
        case Qt::Key_Down: dispatch("down"); return;
        case Qt::Key_Return: case Qt::Key_Enter: case Qt::Key_Space: dispatch("ok"); return;
        default: QWidget::keyPressEvent(e); return;
        }
    }

public:
    ZeroTV() {
        setWindowTitle("ZERO TV");
        setWindowFlags(Qt::Window | Qt::FramelessWindowHint);
        setFocusPolicy(Qt::StrongFocus);
        setAttribute(Qt::WA_OpaquePaintEvent);
        setCursor(Qt::BlankCursor);
        resize(kW, kH);
        bootClock_.start();
        refreshSystem();
        ensureLibrary();
        buildRows(false);
        toastTimer_.setSingleShot(true);
        connect(&toastTimer_, &QTimer::timeout, this, [this]() { toast_.clear(); update(); });
        connect(&animTimer_, &QTimer::timeout, this, [this]() { tick(); });
        connect(&pollTimer_, &QTimer::timeout, this, [this]() { pollRemote(); });
        pollTimer_.start(500);
        connect(&statusTimer_, &QTimer::timeout, this, [this]() {
            const QString oldIp = ipStr_;
            const bool oldPaired = paired_;
            refreshSystem();
            if (page_ == 4) buildRows(true);
            if (oldIp != ipStr_ || oldPaired != paired_ || page_ == 4) update();
        });
        statusTimer_.start(10000);
        auto* clock = new QTimer(this);
        connect(clock, &QTimer::timeout, this, [this]() { if (!player_) update(); });
        clock->start(30000);
        auto* heartbeat = new QTimer(this);
        connect(heartbeat, &QTimer::timeout, this, [this]() { sendHeartbeat(); });
        heartbeat->start(2000);
        sendHeartbeat();
        kick();
    }
};

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    ZeroTV window;
    window.showFullScreen();
    window.setFocus();
    return app.exec();
}
