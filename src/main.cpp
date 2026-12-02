#include <QApplication>
#include <QDateTime>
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
#include <QJsonDocument>
#include <QJsonObject>
#include <QWidget>
#include <algorithm>

class ZeroTV final : public QWidget {
    struct Card { QString title, subtitle, tag; QColor a, b; };
    int section_ = 0;
    int focus_ = 0;
    bool navFocused_ = false;
    qreal pulse_ = 0.0;
    qreal bootProgress_ = 0.0;
    bool booting_ = true;
    bool pulseForward_ = true;
    bool remoteBusy_ = false;
    QString notice_ = "READY";
    const QStringList nav_{"Home", "Discover", "Apps", "Library", "Settings"};
    QNetworkAccessManager network_;
    QTimer pollTimer_;

    QList<Card> cards() const {
        switch (section_) {
        case 1: return {
            {"Featured", "Hand-picked places to start", "EXPLORE", QColor("#4b3b78"), QColor("#1b6170")},
            {"New & notable", "Fresh ideas for your next watch", "NEW", QColor("#8a4265"), QColor("#3b315f")},
            {"Collections", "Browse by mood and genre", "MIX", QColor("#315c75"), QColor("#28365d")},
            {"Watchlist", "Things to come back to", "SAVED", QColor("#56613a"), QColor("#245b55")}
        };
        case 2: return {
            {"YouTube", "Video, music and creators", "APP", QColor("#8e3538"), QColor("#4b202c")},
            {"Web apps", "Online entertainment", "WEB", QColor("#315c88"), QColor("#27345f")},
            {"Local player", "Play files from your library", "MEDIA", QColor("#287064"), QColor("#203e59")},
            {"App settings", "Manage your applications", "TOOLS", QColor("#69518d"), QColor("#2e315d")}
        };
        case 3: return {
            {"All media", "Your videos and music", "LIBRARY", QColor("#286c70"), QColor("#1d3d59")},
            {"Movies", "Your movie collection", "VIDEO", QColor("#75513e"), QColor("#3e3155")},
            {"Music", "Albums and playlists", "AUDIO", QColor("#75466e"), QColor("#34315e")},
            {"Folders", "Browse indexed locations", "FILES", QColor("#52623d"), QColor("#263f4c")}
        };
        case 4: return {
            {"Display", "Resolution and screen options", "SYSTEM", QColor("#315c88"), QColor("#27345f")},
            {"Sound", "Audio output and volume", "AUDIO", QColor("#287064"), QColor("#203e59")},
            {"Remote", "Phone connection and controls", "NETWORK", QColor("#69518d"), QColor("#2e315d")},
            {"About ZERO TV", "Version and device information", "INFO", QColor("#8e5c3a"), QColor("#49304d")}
        };
        default: return {
            {"Continue watching", "Your recent playback will appear here", "RESUME", QColor("#315c88"), QColor("#27345f")},
            {"YouTube", "Videos, music and creators", "APP", QColor("#8e3538"), QColor("#4b202c")},
            {"Your library", "Movies, shows and music", "LIBRARY", QColor("#287064"), QColor("#203e59")},
            {"Discover", "Find something worth watching", "EXPLORE", QColor("#69518d"), QColor("#2e315d")}
        };
        }
    }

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

    void notify(const QString& message) { notice_ = message; update(); }

    void setSection(int next) {
        section_ = (next + nav_.size()) % nav_.size();
        focus_ = 0;
        navFocused_ = false;
        update();
    }

    void dispatch(const QString& action, const QString& value = {}) {
        if (action == "home") {
            setSection(0);
            notify("HOME");
        } else if (action == "back") {
            if (!navFocused_) navFocused_ = true;
            else setSection(0);
            notify("BACK");
        } else if (action == "up") {
            if (!navFocused_) navFocused_ = true;
            else section_ = (section_ + nav_.size() - 1) % nav_.size();
        } else if (action == "down") {
            if (navFocused_) navFocused_ = false;
            else focus_ = (focus_ + 2) % 4;
        } else if (action == "left" || action == "right") {
            const int delta = action == "right" ? 1 : -1;
            if (navFocused_) section_ = (section_ + nav_.size() + delta) % nav_.size();
            else focus_ = (focus_ + 4 + delta) % 4;
        } else if (action == "ok") {
            if (navFocused_) navFocused_ = false;
            else openFocused();
        } else if (action == "open_app") {
            if (value.compare("YouTube", Qt::CaseInsensitive) == 0) {
                setSection(2); focus_ = 0; notify("YOUTUBE SELECTED");
            } else if (value.compare("Media", Qt::CaseInsensitive) == 0) {
                setSection(3); notify("LIBRARY");
            } else if (value.compare("Apps", Qt::CaseInsensitive) == 0) {
                setSection(2); notify("APPS");
            } else {
                setSection(2); notify("APP CATALOGUE");
            }
        } else if (action == "volume_up" || action == "volume_down" || action == "mute") {
            const QString program = QStandardPaths::findExecutable("wpctl");
            if (program.isEmpty()) { notify("AUDIO CONTROL UNAVAILABLE"); return; }
            QStringList args;
            if (action == "mute") args = {"set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"};
            else args = {"set-volume", "@DEFAULT_AUDIO_SINK@", action == "volume_up" ? "5%+" : "5%-"};
            QProcess::startDetached(program, args);
            notify("VOLUME UPDATED");
        } else if (action == "play_pause" || action == "seek_back" || action == "seek_forward") {
            notify("SELECT A MEDIA ITEM FIRST");
        } else if (action == "search") {
            notify("SEARCH WILL BE AVAILABLE IN A FUTURE UPDATE");
        }
        update();
    }

    void openFocused() {
        const auto items = cards();
        if (focus_ < 0 || focus_ >= items.size()) return;
        if (section_ == 0) {
            if (focus_ == 1) { setSection(2); focus_ = 0; notify("YOUTUBE"); }
            else if (focus_ == 2) { setSection(3); notify("YOUR LIBRARY"); }
            else if (focus_ == 3) { setSection(1); notify("DISCOVER"); }
            else notify("NOTHING TO RESUME YET");
        } else if (section_ == 1) {
            notify("DISCOVER COLLECTIONS COMING SOON");
        } else if (section_ == 2) {
            if (focus_ == 0) notify("YOUTUBE APP IS NOT INSTALLED YET");
            else if (focus_ == 1) notify("WEB APP SUPPORT IS NOT CONNECTED");
            else if (focus_ == 2) { setSection(3); notify("OPENING LIBRARY"); }
            else notify("APP MANAGEMENT IS COMING SOON");
        } else if (section_ == 3) {
            notify("MEDIA PLAYER IS NOT CONNECTED YET");
        } else {
            if (focus_ == 0) notify("DISPLAY SETTINGS");
            else if (focus_ == 1) notify("AUDIO SETTINGS");
            else if (focus_ == 2) notify("PHONE REMOTE SETTINGS");
            else notify("ZERO TV · DEVELOPMENT BUILD");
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
                const QJsonObject root = QJsonDocument::fromJson(reply->readAll()).object();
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
            intro.setColorAt(0, QColor("#10152b"));
            intro.setColorAt(.55, QColor("#211c43"));
            intro.setColorAt(1, QColor("#071b27"));
            p.fillRect(0, 0, 1920, 1080, intro);
            p.setPen(Qt::NoPen);
            p.setBrush(QColor(144,119,255,35)); p.drawEllipse(610,100,700,700);
            p.setBrush(QColor(80,220,239,28)); p.drawEllipse(930,360,500,500);
            p.setBrush(QColor("#a88bff")); p.drawRoundedRect(820,330,116,116,34,34);
            label(p,851,409,"Z",72,QColor("#101426"),QFont::Black);
            label(p,968,405,"ZERO",76,QColor("#ffffff"),QFont::Bold);
            label(p,1260,405,"TV",76,QColor("#6de0ef"),QFont::Bold);
            label(p,824,488,"YOUR SCREEN. YOUR RULES.",22,QColor("#b7c2df"),QFont::DemiBold);
            p.setBrush(QColor(255,255,255,35)); p.drawRoundedRect(820,570,520,5,3,3);
            p.setBrush(QColor("#8edcf0")); p.drawRoundedRect(820,570,int(520*std::clamp(bootProgress_,0.0,1.0)),5,3,3);
            label(p,820,625,"PREPARING YOUR ENTERTAINMENT",14,QColor("#8292b5"),QFont::DemiBold);
            return;
        }

        QLinearGradient bg(0,0,0,1080);
        bg.setColorAt(0,QColor("#151b2d")); bg.setColorAt(.55,QColor("#090d16")); bg.setColorAt(1,QColor("#07090e"));
        p.fillRect(0,0,1920,1080,bg);
        QLinearGradient glow(300,180,1800,850);
        glow.setColorAt(0,QColor(75,88,170,45+int(pulse_*25)));
        glow.setColorAt(1,QColor(9,13,21,0));
        p.setPen(Qt::NoPen); p.setBrush(glow); p.drawRoundedRect(300,160,1540,700,48,48);

        p.fillRect(0,0,300,1080,QColor(8,11,18,248));
        label(p,48,86,"ZERO",48,QColor("#f4f6fa"),QFont::Bold);
        label(p,164,86,"TV",48,QColor("#83aaff"),QFont::Bold);
        label(p,50,119,"SMART ENTERTAINMENT",13,QColor("#718096"),QFont::DemiBold);
        for (int i=0;i<nav_.size();++i) {
            const int y=218+i*78;
            const bool active=i==section_;
            if (active) {
                p.setBrush(navFocused_?QColor("#34486a"):QColor("#202d43"));
                p.setPen(QPen(navFocused_?QColor("#b5a2ff"):QColor("#526d9c"),navFocused_?3:1));
                p.drawRoundedRect(24,y-40,252,58,14,14);
                p.fillRect(24,y-40,4,58,QColor("#8e9fff"));
            }
            label(p,58,y,nav_[i],23,active?QColor("#f6f8ff"):QColor("#929daf"),active?QFont::DemiBold:QFont::Normal);
        }
        label(p,50,964,"HDMI DISPLAY",13,QColor("#65748a"),QFont::DemiBold);
        label(p,50,994,"1920  /  1080",15,QColor("#a8b5c9"));
        label(p,350,76,"YOUR SPACE  /  ZERO TV",14,QColor("#91a3bd"),QFont::DemiBold);
        const QString heading = section_==0?"Good to see you.":nav_[section_]+".";
        label(p,350,164,heading,52,QColor("#f8f9fc"),QFont::Bold);
        QString desc;
        switch(section_) {
            case 1: desc="Find your next favourite thing."; break;
            case 2: desc="Your entertainment apps, all together."; break;
            case 3: desc="Your personal collection."; break;
            case 4: desc="Make ZERO TV feel like yours."; break;
            default: desc="Everything you love, in one place.";
        }
        label(p,352,210,desc,21,QColor("#9caabd"));
        label(p,1660,80,QDateTime::currentDateTime().toString("HH:mm"),40,QColor("#f5f7fc"),QFont::DemiBold);

        QLinearGradient hero(350,255,1820,555);
        hero.setColorAt(0,QColor("#293b70")); hero.setColorAt(.48,QColor("#563d79")); hero.setColorAt(1,QColor("#176477"));
        p.setBrush(hero); p.setPen(QPen(QColor("#7182bd"),1)); p.drawRoundedRect(350,250,1470,300,28,28);
        p.setPen(Qt::NoPen); p.setBrush(QColor(150,125,255,45)); p.drawEllipse(1400,190,420,420);
        p.setBrush(QColor(93,220,239,36)); p.drawEllipse(1560,300,270,270);
        p.setBrush(QColor(255,119,181,28)); p.drawEllipse(1250,320,220,220);
        label(p,425,326,"✦  ZERO TV  /  "+nav_[section_].toUpper(),15,QColor("#d8d8ff"),QFont::DemiBold);
        QString hero1,hero2;
        switch(section_) {
            case 1: hero1="Something good"; hero2="starts here."; break;
            case 2: hero1="Your apps."; hero2="One destination."; break;
            case 3: hero1="Your collection,"; hero2="beautifully organised."; break;
            case 4: hero1="Make it yours."; hero2="Every detail, your way."; break;
            default: hero1="Entertainment,"; hero2="without the noise.";
        }
        label(p,425,405,hero1,48,QColor("#ffffff"),QFont::Bold);
        label(p,425,461,hero2,48,QColor("#ffffff"),QFont::Bold);
        label(p,429,508,"Your screen. Your rules.",20,QColor("#d2d9f5"));

        label(p,350,616,section_==0?"PICK UP WHERE YOU LEFT OFF":"EXPLORE  /  "+nav_[section_].toUpper(),14,QColor("#91a3bd"),QFont::DemiBold);
        const auto items=cards();
        const int cardW=345,cardY=660,gap=24;
        for(int i=0;i<items.size();++i) {
            const int x=350+i*(cardW+gap);
            const bool selected=i==focus_&&!navFocused_;
            p.setBrush(selected?QColor("#263650"):QColor("#171f2d"));
            p.setPen(QPen(selected?QColor("#a99aff"):QColor("#273246"),selected?3:1));
            p.drawRoundedRect(x,cardY,cardW,252,20,20);
            QLinearGradient art(x+12,cardY+12,x+cardW-12,cardY+148);
            art.setColorAt(0,items[i].a.lighter(145)); art.setColorAt(1,items[i].b.darker(125));
            p.setPen(Qt::NoPen); p.setBrush(art); p.drawRoundedRect(x+12,cardY+12,cardW-24,142,15,15);
            p.setBrush(QColor(255,255,255,30)); p.drawEllipse(x+cardW-145,cardY-18,175,175);
            p.setBrush(QColor(255,255,255,18)); p.drawEllipse(x+cardW-98,cardY+34,105,105);
            p.setBrush(QColor(7,12,24,80)); p.drawRoundedRect(x+30,cardY+35,82,82,20,20);
            if(i==0){ p.setBrush(QColor("#ffffff")); p.drawEllipse(x+55,cardY+60,34,34); }
            else if(i==1){ QPolygon tri; tri<<QPoint(x+58,cardY+54)<<QPoint(x+58,cardY+101)<<QPoint(x+96,cardY+78); p.setBrush(QColor("#ffffff")); p.drawPolygon(tri); }
            else if(i==2){ p.setBrush(QColor("#d8f6ff")); p.drawRoundedRect(x+48,cardY+61,48,32,7,7); p.setBrush(QColor("#9de8ef")); p.drawRoundedRect(x+48,cardY+54,22,10,4,4); }
            else { p.setPen(QPen(QColor("#ffffff"),5,Qt::SolidLine,Qt::RoundCap)); p.drawLine(x+71,cardY+54,x+71,cardY+106); p.drawLine(x+45,cardY+80,x+97,cardY+80); p.setPen(Qt::NoPen); }
            label(p,x+24,cardY+190,items[i].title,20,QColor("#f5f7fb"),QFont::DemiBold);
            label(p,x+24,cardY+220,items[i].subtitle,13,QColor("#9baabd"));
            label(p,x+24,cardY+247,items[i].tag,10,QColor("#aebce0"),QFont::Bold);
        }
        label(p,350,1018,"↑  MENU     ↓  CONTENT     ←  →  MOVE     OK  SELECT     BACK  RETURN",13,QColor("#77869d"));
        label(p,1500,1018,notice_,12,QColor("#91a3bd"),QFont::DemiBold);
    }

    void keyPressEvent(QKeyEvent* e) override {
        switch(e->key()) {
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
        setWindowFlags(Qt::Window|Qt::FramelessWindowHint);
        setFocusPolicy(Qt::StrongFocus);
        setAttribute(Qt::WA_OpaquePaintEvent);
        resize(1920,1080);
        pollTimer_.setInterval(500);
        connect(&pollTimer_,&QTimer::timeout,this,[this](){pollRemote();});
        pollTimer_.start();
        QTimer* heartbeat=new QTimer(this);
        connect(heartbeat,&QTimer::timeout,this,[this](){sendHeartbeat();});
        heartbeat->start(2000); sendHeartbeat();
        QTimer* animation=new QTimer(this);
        connect(animation,&QTimer::timeout,this,[this](){
            if(booting_){bootProgress_+=.025;if(bootProgress_>=1.0)booting_=false;}
            pulse_+=pulseForward_?.018:-.018;
            if(pulse_>=1.0)pulseForward_=false;
            if(pulse_<=0.0)pulseForward_=true;
            update();
        });
        animation->start(50);
    }
};

int main(int argc,char** argv){
    QApplication app(argc,argv);
    ZeroTV window;
    window.showFullScreen();
    window.setFocus();
    return app.exec();
}
