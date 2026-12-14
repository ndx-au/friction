// SPDX-License-Identifier: GPL-3.0-only
#include "editorbridge.h"

#include "GUI/mainwindow.h"
#include "Private/document.h"
#include "canvas.h"
#include "Animators/qpointfanimator.h"
#include "Animators/qrealanimator.h"
#include "Animators/qrealkey.h"
#include "Animators/transformanimator.h"
#include "Boxes/rectangle.h"
#include "Boxes/textbox.h"

#include <QApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocalServer>
#include <QLocalSocket>
#include <QRegularExpression>
#include <QTemporaryFile>
#include <QTimer>
#include <QScopedValueRollback>
#include <QUuid>
#include <sys/stat.h>
#include <unistd.h>

namespace {
using Object = QJsonObject;
using Array = QJsonArray;

QString freshId() { return QUuid::createUuid().toString(QUuid::WithoutBraces); }
Object error(const QString &code) { return {{"Error", code}}; }
bool token(const QString &s) { return !s.isEmpty() && s.size() <= 128; }

bool privateDirectory(const QString &path)
{
    struct stat st;
    return QDir::isAbsolutePath(path) &&
           lstat(QFile::encodeName(path).constData(), &st) == 0 &&
           S_ISDIR(st.st_mode) && st.st_uid == geteuid() && !(st.st_mode & 0077);
}

void send(QLocalSocket *client, const QString &id, Object result)
{
    if (!client || client->state() != QLocalSocket::ConnectedState) return;
    result["ID"] = id;
    result["Version"] = 1;
    auto bytes = QJsonDocument(result).toJson(QJsonDocument::Compact);
    if (bytes.size() >= 4 * 1024 * 1024) {
        bytes = QJsonDocument(Object{{"ID", id}, {"Version", 1}, {"Error", "busy"}})
                    .toJson(QJsonDocument::Compact);
    }
    client->write(bytes + '\n');
    client->disconnectFromServer();
}

// Remain on the application's event thread. No processEvents or nested waits.
class EditorBridge final : public QObject {
public:
    EditorBridge(Document &document, MainWindow &window)
        : QObject(&window), doc(document), ui(window)
    {
        connect(&server, &QLocalServer::newConnection, this, [this] { accept(); });
        connect(&doc, &Document::activeSceneSet, this, [this](Canvas *c) { bind(c); });
        connect(&doc, &Document::documentChanged, this, [this] { changed(); });
        connect(&doc, &Document::evFilePathChanged, this, [this] { bind(doc.fActiveScene); });
        bind(doc.fActiveScene);
    }

    bool listen(const QString &path)
    {
        if (!token(instance) || !QDir::isAbsolutePath(path) ||
            !privateDirectory(QFileInfo(path).absolutePath())) return false;
        server.setSocketOptions(QLocalServer::UserAccessOption);
        server.setMaxPendingConnections(8);
        return server.listen(path);
    }

private:
    void accept()
    {
        while (auto *socket = server.nextPendingConnection()) {
            if (connections >= 8) {
                socket->abort();
                socket->deleteLater();
                continue;
            }
            ++connections;
            socket->setReadBufferSize(16385);
            connect(socket, &QLocalSocket::disconnected, socket, &QObject::deleteLater);
            connect(socket, &QObject::destroyed, this, [this] { --connections; });
            QTimer::singleShot(31000, socket, [socket] { socket->abort(); });
            auto read = [this, socket] {
                if (socket->property("accepted").toBool()) return;
                if (socket->bytesAvailable() > 16384) {
                    socket->setProperty("accepted", true);
                    send(socket, {}, error("invalid"));
                    return;
                }
                if (!socket->canReadLine()) return;
                socket->setProperty("accepted", true);
                const auto input = QJsonDocument::fromJson(socket->readLine()).object();
                const auto id = input.value("ID").toString();
                if (!token(id) || socket->bytesAvailable()) {
                    send(socket, {}, error("invalid"));
                    return;
                }
                if (dispatching) {
                    send(socket, id, error("busy"));
                    return;
                }
                QScopedValueRollback<bool> guard(dispatching, true);
                try {
                    auto result = dispatch(input, socket);
                    if (!result.isEmpty()) send(socket, id, result);
                } catch (...) {
                    send(socket, id, error("unknown"));
                }
            };
            connect(socket, &QLocalSocket::readyRead, this, read);
            read();
        }
    }

    void changed()
    {
        ++revision;
        history.clear();
    }

    void bind(Canvas *canvas)
    {
        if (scene) disconnect(scene, nullptr, this, nullptr);
        scene = canvas;
        epoch = freshId();
        revision = 1;
        history.clear();
        receipts.clear();
        if (!scene) return;
        const auto mark = [this] { changed(); };
        connect(scene, &Canvas::objectSelectionChanged, this, mark);
        connect(scene, &Canvas::currentFrameChanged, this, mark);
        connect(scene, &Canvas::dimensionsChanged, this, mark);
        connect(scene, &Canvas::fpsChanged, this, mark);
        connect(scene, &Canvas::newFrameRange, this, mark);
        connect(scene, &Property::prp_nameChanged, this, mark);
        connect(scene, &Property::prp_absFrameRangeChanged, this, mark);
    }

    Array capabilities() const
    {
        Array result{"inspect", "preview"};
        if (edits) {
            for (auto action : {"animate", "undo", "redo", "receipt"}) result.append(action);
            if (privateDirectory(copies)) result.append("save_copy");
        }
        return result;
    }

    QString handle(BoundingBox *box) const
    {
        return epoch + ":" + QString::number(box->getDocumentId());
    }

    bool supported(BoundingBox *box) const
    {
        if (box->getParentGroup() != scene || box->isLocked() || box->hasTransformEffects() ||
            !(dynamic_cast<RectangleBox *>(box) || dynamic_cast<TextBox *>(box))) return false;
        auto transform = box->getBoxTransformAnimator();
        if (!transform) return false;
        for (auto prop : {transform->getScaleAnimator(), transform->getPivotAnimator(),
                          transform->getShearAnimator()}) {
            if (prop->anim_hasKeys() || prop->getXAnimator()->hasExpression() ||
                prop->getYAnimator()->hasExpression()) return false;
        }
        auto pos = transform->getPosAnimator();
        auto x = pos->getXAnimator();
        auto y = pos->getYAnimator();
        if (x->hasExpression() || y->hasExpression() || x->prp_getTotalFrameShift() ||
            transform->getRotAnimator()->hasExpression() ||
            transform->getRotAnimator()->anim_hasKeys() ||
            !transform->getInheritedTransform().isIdentity() ||
            QTransform(transform->getRelativeTransform()).type() > QTransform::TxTranslate) return false;
        if (!x->anim_hasKeys()) return true;
        if (x->anim_getKeys().count() != 2 || !x->anim_getKeyAtRelFrame(0)) return false;
        for (auto key : x->anim_getKeys()) {
            auto point = static_cast<QrealKey *>(key);
            if (point->getC0Enabled() || point->getC1Enabled()) return false;
        }
        return true;
    }

    struct Row { BoundingBox *box; QString parent; };

    bool collect(ContainerBox *group, QList<Row> &rows, int depth) const
    {
        if (depth > 32) return false;
        for (auto box : group->getContainedBoxes()) {
            if (rows.size() >= 5000) return false;
            rows.append(Row{box, group == scene ? QString() : handle(group)});
            auto sub = dynamic_cast<ContainerBox *>(box);
            if (sub && !collect(sub, rows, depth + 1)) return false;
        }
        return true;
    }

    Object inspect(const Object &query) const
    {
        auto cursor = query.value("cursor").toString();
        int begin = cursor.isEmpty() ? 0 : cursor.toInt();
        if ((!cursor.isEmpty() && (!begin || QString::number(begin) != cursor ||
                                   query.value("epoch") != epoch || query.value("revision") != revision)) ||
            (!query.value("epoch").toString().isEmpty() && query.value("epoch") != epoch) ||
            (query.value("revision").toInt() && query.value("revision") != revision))
            return error("stale");
        int frame = query.contains("frame") ? query.value("frame").toInt(INT_MIN)
                                            : scene->getCurrentFrame();
        if (frame < scene->getMinFrame() || frame > scene->getMaxFrame()) return error("invalid");
        QList<Row> rows;
        if (!collect(scene, rows, 0)) return error("busy");
        if (begin < 0 || (begin && begin >= rows.size())) return error("invalid");
        Array objects;
        const int end = qMin(begin + 50, rows.size());
        for (int i = begin; i < end; ++i) {
            auto box = rows[i].box;
            auto pos = box->getTransformAnimator()->getPosAnimator();
            auto x = pos->getXAnimator();
            Array keys;
            if (x->anim_getKeys().count() > 1000) return error("busy");
            for (auto item : x->anim_getKeys()) {
                auto key = static_cast<QrealKey *>(item);
                keys.append(Object{{"frame",key->getAbsFrame()}, {"x",key->getValue()}});
            }
            objects.append(Object{{"handle",handle(box)}, {"parent",rows[i].parent},
                {"name",box->prp_getName()}, {"type",int(box->getBoxType())},
                {"selected",box->isSelected()}, {"supported",supported(box)},
                {"x",x->getEffectiveValueAtAbsFrame(frame)},
                {"y",pos->getYAnimator()->getEffectiveValueAtAbsFrame(frame)}, {"keys",keys}});
        }
        Object page{{"instance",instance}, {"document","active"}, {"scene","active"},
                    {"scene_name",scene->prp_getName()}, {"epoch",epoch}, {"revision",revision},
                    {"version",1}, {"capabilities",capabilities()}, {"objects",objects},
                    {"width",scene->getCanvasWidth()}, {"height",scene->getCanvasHeight()},
                    {"fps",scene->getFps()}, {"start",scene->getMinFrame()},
                    {"end",scene->getMaxFrame()}, {"playhead",scene->getCurrentFrame()}};
        if (end < rows.size()) page["cursor"] = QString::number(end);
        return {{"Page",page}};
    }

    Object animate(const Object &command);
    Object saveCopy(const QString &name);
    Object preview(const Object &request, QLocalSocket *socket);
    Object dispatch(const Object &request, QLocalSocket *socket);

    Document &doc;
    MainWindow &ui;
    QLocalServer server;
    const QString instance = qEnvironmentVariable("FRICTION_INSTANCE");
    const QString copies = qEnvironmentVariable("FRICTION_COPIES");
    const bool edits = qEnvironmentVariable("FRICTION_EDITS") == "1";
    const QString generation = freshId();
    QPointer<Canvas> scene;
    QString epoch, history, historyActor;
    int revision = 1, connections = 0, renders = 0;
    bool dispatching = false;
    struct Record { QString actor; QString action; Object command; Object receipt; };
    QHash<QString,Record> receipts;
};

Object EditorBridge::animate(const Object &command)
{
    const auto keys = command.value("keys").toArray();
    if (keys.size() != 2 || scene->getMinFrame() > 0 ||
        keys.at(0).toObject().value("frame").toInt(-1) != 0) return error("invalid");
    const auto end = keys.at(1).toObject().value("frame").toInt(-1);
    if (end <= 0 || end > scene->getMaxFrame()) return error("invalid");

    BoundingBox *selected = nullptr;
    for (auto box : scene->getContainedBoxes()) {
        if (box->isSelected() && handle(box) == command.value("handle").toString()) selected = box;
    }
    if (!selected || scene->getSelectedBoxesCount() != 1) return error("stale");
    if (!supported(selected)) return error("unsupported");
    auto x = selected->getTransformAnimator()->getPosAnimator()->getXAnimator();
    for (const auto item : keys) {
        const auto value = item.toObject().value("x");
        if (!value.isDouble() || value.toDouble() < x->getMinPossibleValue() ||
            value.toDouble() > x->getMaxPossibleValue()) return error("invalid");
    }

    // Allocate and validate the whole replacement before touching the timeline.
    const auto first = enve::make_shared<QrealKey>(keys.at(0).toObject().value("x").toDouble(), 0, x);
    const auto last = enve::make_shared<QrealKey>(keys.at(1).toObject().value("x").toDouble(), end, x);
    scene->pushUndoRedoName("Friction position keys");
    if (!x->anim_hasKeys()) {
        // Removing the last key retains its current value. Restore the original static x too.
        const QPointer<QrealAnimator> channel(x);
        const auto base = x->getCurrentBaseValue();
        scene->addUndoRedo("Original position", [channel, base] {
            if (channel) channel->setCurrentBaseValue(base);
        }, [] {});
    } else {
        const auto previous = x->anim_getKeys();
        for (auto key : previous) x->anim_removeKeyAction(key->ref<Key>());
    }
    x->anim_appendKeyAction(first);
    x->anim_appendKeyAction(last);
    x->prp_afterWholeInfluenceRangeChanged();
    doc.actionFinished();
    history = "undo";
    return {};
}

Object EditorBridge::saveCopy(const QString &name)
{
    static const QRegularExpression safe("\\A[A-Za-z0-9][A-Za-z0-9_.-]{0,110}\\.friction\\z");
    if (!privateDirectory(copies) || !safe.match(name).hasMatch()) return error("forbidden");
    const auto destination = QDir(copies).filePath(name);
    if (QFileInfo::exists(destination) || QFileInfo(destination).isSymLink() ||
        QFileInfo(destination) == QFileInfo(doc.fEvFile)) return error("conflict");

    // Never pass the requested path to the overwrite-capable native writer.
    // Stage in the same directory to preserve relative asset paths. link(2)
    // publishes atomically and cannot clobber a file created in the meantime.
    QTemporaryFile stage(QDir(copies).filePath(".editor-XXXXXX.friction"));
    if (!stage.open()) return error("unknown");
    const auto path = stage.fileName();
    stage.close();
    try {
        ui.saveToFile(path, false);
    } catch (...) {
        BoundingBox::sClearWriteBoxes();
        return error("unknown");
    }
    if (QFileInfo(path).size() <= 0) return error("unknown");
    if (::link(QFile::encodeName(path).constData(), QFile::encodeName(destination).constData()))
        return error(errno == EEXIST ? "conflict" : "unknown");
    return {};
}

Object EditorBridge::preview(const Object &request, QLocalSocket *socket)
{
    const auto sample = request.value("Render").toObject();
    const int frame = sample.value("frame").toInt(INT_MIN);
    if (frame < scene->getMinFrame() || frame > scene->getMaxFrame()) return error("invalid");
    const int width = scene->getCanvasWidth(), height = scene->getCanvasHeight();
    if (width <= 0 || height <= 0 || qint64(width)*height > 4194304 ||
        !qFuzzyCompare(scene->getResolution(), qreal(1))) return error("unsupported");
    if (renders >= 2) return error("busy");
    auto task = scene->queExternalRender(frame, true);
    if (!task) return error("busy");
    ++renders;
    const QPointer<EditorBridge> bridge(this);
    const QPointer<QLocalSocket> client(socket);
    const auto id = request.value("ID").toString();
    auto finish = [bridge, client, id, sample, width, height](BoxRenderData *result) {
        if (!bridge) return;
        --bridge->renders;
        if (!client) return;
        if (!bridge->scene || sample.value("epoch") != bridge->epoch ||
            sample.value("revision") != bridge->revision) return send(client, id, error("stale"));
        if (!result) return send(client, id, error("cancelled"));
        auto image = result->fRenderedImage;
        if (!image || image->width() != width || image->height() != height)
            return send(client, id, error("unknown"));
        const auto png = image->encodeToData(SkEncodedImageFormat::kPNG, 100);
        if (!png || png->size() > 2*1024*1024) return send(client, id, error("busy"));
        Object artifact = sample;
        artifact["width"] = width;
        artifact["height"] = height;
        artifact["png"] = QString::fromLatin1(
            QByteArray(static_cast<const char *>(png->data()), int(png->size())).toBase64());
        send(client, id, {{"Artifact", artifact}});
    };
    task->addDependent({[finish, raw=task.get()] { finish(raw); },
                        [finish] { finish(nullptr); }});
    doc.updateScenes();
    return {};
}

Object EditorBridge::dispatch(const Object &request, QLocalSocket *socket)
{
    if (request.value("Version") != 1) return error("unsupported");
    auto action = request.value("Action").toString();
    if (action == "hello") return {{"Generation",generation}, {"Instance",instance},
                                   {"Capabilities",capabilities()}};
    auto actor = request.value("Actor").toString();
    if (!token(actor)) return error("forbidden");
    const auto command = request.value(action == "inspect" ? "Read" :
                                     action == "preview" ? "Render" : "Write").toObject();
    if (command.value("instance") != instance || command.value("document") != "active" ||
        command.value("scene") != "active") return error("missing");
    if (!scene || scene != *doc.fActiveScene) return error("missing");
    if (QApplication::activeModalWidget() || QApplication::mouseButtons() ||
        scene->isPreviewingOrRendering()) return error("busy");
    if (action == "inspect") return inspect(command);
    if (command.value("epoch") != epoch) return error("stale");
    if (action == "preview") {
        if (command.value("revision") != revision) return error("stale");
        return preview(request, socket);
    }
    if (!edits) return error("forbidden");
    const auto op = command.value("operation_id").toString();
    if (!token(op)) return error("invalid");
    auto it = receipts.constFind(op);
    if (it != receipts.constEnd()) {
        if (it->actor != actor) return error("forbidden");
        if (action != "receipt" && (it->action != action || it->command != command))
            return error("conflict");
        return {{"Receipt",it->receipt}};
    }
    if (action == "receipt") return error("missing");
    if (command.value("revision") != revision) return error("stale");
    if (receipts.size() >= 1024) return error("busy");
    // Never combine a pending manual action with a bridge operation.
    if (scene->newUndoRedoSet()) {
        emit doc.documentChanged();
        return error("stale");
    }
    Object result;
    if (action == "animate") {
        result = animate(command);
        if (result.isEmpty()) historyActor = actor;
    } else if (action == "undo" || action == "redo") {
        if (action != history || historyActor != actor) return error("conflict");
        auto stack = scene->undoRedoStack();
        const bool undo = action == "undo";
        if (!(undo ? stack->undo() : stack->redo())) return error("conflict");
        doc.updateScenes();
        emit doc.documentChanged();
        history = undo ? "redo" : "undo";
    } else if (action == "save_copy") {
        result = saveCopy(command.value("destination").toString());
    } else return error("unsupported");
    if (!result.isEmpty()) return result;
    ++revision;
    Object receipt{{"status","committed"}, {"operation_id",op},
                   {"epoch",epoch}, {"revision",revision}};
    if (action == "save_copy") receipt["destination"] = command.value("destination");
    receipts.insert(op, Record{actor, action, command, receipt});
    return {{"Receipt",receipt}};
}
} // namespace

void startEditorBridge(Document &document, MainWindow &window)
{
    const auto path = qEnvironmentVariable("FRICTION_SOCKET");
    if (path.isEmpty()) return;
    auto bridge = new EditorBridge(document, window);
    if (!bridge->listen(path)) {
        delete bridge;
        qWarning("Friction editor bridge unavailable");
    }
}
