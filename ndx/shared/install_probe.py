"""Instrument a disposable copy of Friction's main.cpp for native file checks."""

from pathlib import Path
import sys


def install(main):
    source = main.read_text()

    def inject(anchor, replacement):
        nonlocal source
        if source.count(anchor) != 1:
            raise ValueError(f"expected exactly one {anchor!r} in {main}")
        source = source.replace(anchor, replacement)

    inject('#include "GUI/mainwindow.h"', '''#include "GUI/mainwindow.h"
#include "canvas.h"
#include <QTimer>
#include <QDir>
#include <QStandardPaths>
#include <QFileInfo>''')
    inject('    const bool isRenderer = false;', '''    const bool ndxProbe = argc == 2 && QString::fromLocal8Bit(argv[1]) == "--ndx-roundtrip";
    if (ndxProbe) {
        argc = 1;
        argv[1] = nullptr;
        QStandardPaths::setTestModeEnabled(true);
        QSettings::setDefaultFormat(QSettings::IniFormat);
    }
    const bool isRenderer = false;''')
    inject('    if (firstRun) {', '    if (firstRun && !ndxProbe) {')
    inject('    AppSupport::initXDGDesktop(isRenderer);',
           '    if (!ndxProbe) AppSupport::initXDGDesktop(isRenderer);')
    inject('    splash.finish(&w);', '    if (!ndxProbe) splash.finish(&w);')
    inject('    w.show();', '''    if (ndxProbe) {
        w.setAttribute(Qt::WA_DontShowOnScreen);
        w.setAttribute(Qt::WA_ShowWithoutActivating);
        QTimer::singleShot(250, &w, [&]() {
            const QString path = QDir::current().absoluteFilePath("ndx-roundtrip.friction");
            if (QFileInfo(path).exists() || QFileInfo(path).isSymLink() || !document.fScenes.isEmpty()) {
                app.exit(21);
                return;
            }
            auto scene = document.createNewScene();
            scene->setCanvasSize(1280, 720);
            scene->setFps(30);
            scene->setFrameRange({0, 59}, false);
            document.actionFinished();
            w.saveFile(path);
            if (QFileInfo(path).size() <= 0 || document.fEvFile != path) {
                app.exit(22);
                return;
            }
            w.clearAll();
            if (!document.fScenes.isEmpty()) {
                app.exit(23);
                return;
            }
            w.openFile(path);
            if (document.fScenes.size() != 1 || document.fEvFile != path) {
                app.exit(24);
                return;
            }
            const auto loaded = document.fScenes.first().get();
            const auto range = loaded->getFrameRange();
            if (loaded->getCanvasWidth() != 1280 || loaded->getCanvasHeight() != 720 ||
                loaded->getFps() != 30 || range.fMin != 0 || range.fMax != 59) {
                app.exit(25);
                return;
            }
            std::cout << "NDX_ROUNDTRIP_OK " << app.applicationVersion().toStdString()
                      << " " << app.platformName().toStdString()
                      << " 1280x720 30fps frames=0-59" << std::endl;
            w.close();
        });
    }
    w.show();''')
    main.write_text(source)


if __name__ == "__main__":
    install(Path(sys.argv[1]))
