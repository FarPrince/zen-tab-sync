pragma Singleton
import QtQuick

// Material Icons code points, the same in every style (Material Icons, Round, Outlined, Sharp). Look more up at
// https://fonts.google.com/icons, or in the codepoints file of github.com/google/material-design-icons.
// Every one here is checked against the bundled MaterialIconsRound-Regular.otf (fc-query --format '%{charset}').
QtObject {
    readonly property string add: ""
    readonly property string archive: ""
    readonly property string arrowBack: ""
    readonly property string arrowForward: ""
    readonly property string backup: ""
    readonly property string brightnessAuto: ""
    readonly property string check: ""
    readonly property string checkCircle: ""
    readonly property string close: ""
    readonly property string cloudUpload: ""
    readonly property string computer: ""
    readonly property string contentCopy: ""
    readonly property string darkMode: ""   // brightness_2: the bundled font (4.0) has no dark_mode
    readonly property string desktopWindows: ""
    readonly property string download: ""
    readonly property string error: ""
    readonly property string flag: ""
    readonly property string folder: ""
    readonly property string folderOpen: ""
    readonly property string history: ""
    readonly property string info: ""
    readonly property string lightMode: ""  // wb_sunny: nor light_mode
    readonly property string lock: ""
    readonly property string openInNew: ""
    readonly property string palette: ""
    readonly property string pause: ""
    readonly property string refresh: ""
    readonly property string restore: ""    // settings_backup_restore
    readonly property string schedule: ""
    readonly property string security: ""
    readonly property string settings: ""
    readonly property string storage: ""
    readonly property string sync: ""
    readonly property string syncAlt: ""
    readonly property string undo: ""
    readonly property string upload: ""
    readonly property string warning: ""
}
