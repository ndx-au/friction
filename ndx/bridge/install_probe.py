"""Inject an isolated native qualification scene into a disposable source tree."""

from pathlib import Path
import sys


def install(main):
    source = main.read_text()

    def replace(anchor, replacement):
        nonlocal source
        if source.count(anchor) != 1:
            raise ValueError(f"expected exactly one {anchor!r}")
        source = source.replace(anchor, replacement)

    replace('#include "editorbridge.h"', '''#include "editorbridge.h"
#include "canvas.h"
#include "Boxes/rectangle.h"
#include "Animators/transformanimator.h"
#include "Animators/qpointfanimator.h"
#include "Animators/outlinesettingsanimator.h"
#include <QStandardPaths>
#include <QTimer>''')
    replace('    const bool isRenderer = false;', '''    if (argc != 2 || QString::fromLocal8Bit(argv[1]) != "--bridge-probe") return 20;
    argc = 1;
    argv[1] = nullptr;
    QStandardPaths::setTestModeEnabled(true);
    QSettings::setDefaultFormat(QSettings::IniFormat);
    const bool isRenderer = false;''')
    replace('    if (firstRun) {', '    if (false && firstRun) {')
    replace('    AppSupport::initXDGDesktop(isRenderer);', '')
    replace('    w.show();', '''    w.setAttribute(Qt::WA_DontShowOnScreen);
    w.setAttribute(Qt::WA_ShowWithoutActivating);
    w.show();
    QTimer::singleShot(250, &w, [&]() {
        const auto source = QDir::current().absoluteFilePath("source.friction");
        if (!document.fScenes.isEmpty() || QFileInfo::exists(source) || QFileInfo(source).isSymLink()) {
            app.exit(21);
            return;
        }
        auto scene = document.createNewScene();
        scene->setCanvasSize(1280, 720);
        scene->setFps(30);
        scene->setFrameRange({0, 59}, false);
        scene->setResolution(1);
        document.setActiveScene(scene);
        scene->prp_setName("Original");
        auto rectangle = [scene](QString name, QColor color, int x, int y, int w, int h) {
            auto box = enve::make_shared<RectangleBox>();
            scene->addContained(box);
            box->prp_setName(name);
            box->getFillSettings()->setPaintType(FLATPAINT);
            box->getFillSettings()->setCurrentColor(color);
            box->getStrokeSettings()->setPaintType(NOPAINT);
            box->setTopLeftPos({0, 0});
            box->setBottomRightPos(QPointF(w, h));
            box->getTransformAnimator()->setPosition(x, y);
            return box;
        };
        rectangle("Background", Qt::white, 0, 0, 1280, 720)->setLocked(true);
        if (qEnvironmentVariableIsSet("NDX_LARGE_FIXTURE"))
            for (int i = 0; i < 98; ++i) rectangle("Extra", Qt::black, i, 0, 1, 1);
        rectangle("Badge", Qt::blue, 800, 400, 80, 60);
        auto target = rectangle("Badge", Qt::red, 100, 160, 80, 60);
        scene->clearBoxesSelection();
        scene->addBoxToSelection(target.get());
        document.actionFinished();
        w.saveFile(source);
        scene->prp_setName("Unsaved-729");
        document.actionFinished();

        auto timer = new QTimer(&w);
        QObject::connect(timer, &QTimer::timeout, &w, [&]() {
            if (QFile::remove("move")) {
                auto c = document.fScenes.first().get();
                c->moveSelectedBoxesStartAndFinish(QPointF(0, 40));
                document.actionFinished();
            }
            if (QFile::remove("reopen")) {
                w.clearAll();
                w.openFile(QDir::current().absoluteFilePath("copy.friction"));
                if (document.fScenes.size() != 1) { app.exit(22); return; }
                auto c = document.fScenes.first().get();
                document.setActiveScene(c);
                c->addBoxToSelection(c->getContainedBoxes().first());
                document.actionFinished();
            }
            if (QFile::remove("finish")) { w.clearAll(); app.exit(0); }
        });
        timer->start(50);
    });''')
    main.write_text(source)


if __name__ == "__main__":
    install(Path(sys.argv[1]))
