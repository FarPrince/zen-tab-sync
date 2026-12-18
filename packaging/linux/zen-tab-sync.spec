Name:           zen-tab-sync
Version:        2.1.1
Release:        1%{?dist}
Summary:        Sync Zen browser tabs and workspaces between Fedora and Windows

License:        GPL-3.0-or-later
URL:            https://github.com/FarPrince/zen-tab-sync
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

Requires:       python3
# The window is Qt Quick: PySide6 6.9+ and the QML modules it imports
Requires:       python3-pyside6 >= 6.9
Requires:       qt6-qtdeclarative

%description
Zen Tab Sync copies Zen browser's tab/workspace session-state files
byte-for-byte between a Fedora and a Windows install (dual-boot, same
machine) via a shared drive, so pinned tabs, nested folders, and
workspace structure survive exactly instead of being flattened into a
plain URL list. Includes a Material 3 Expressive desktop window (PySide6 +
Qt Quick) and a --cli mode for scripted use.

%prep
%setup -q

%build
# Nothing to build: Python and QML.

%install
rm -rf %{buildroot}
install -Dm755 zen_tab_sync.py %{buildroot}%{_datadir}/zen-tab-sync/zen_tab_sync.py
install -Dm644 zen_tab_sync_qt.py %{buildroot}%{_datadir}/zen-tab-sync/zen_tab_sync_qt.py
mkdir -p %{buildroot}%{_datadir}/zen-tab-sync/qml
cp -a qml/. %{buildroot}%{_datadir}/zen-tab-sync/qml/
install -Dm644 zen_tab_sync_config.example.json %{buildroot}%{_datadir}/zen-tab-sync/zen_tab_sync_config.example.json
install -Dm644 README.md %{buildroot}%{_datadir}/zen-tab-sync/README.md

install -Dm644 packaging/linux/zen-tab-sync.desktop %{buildroot}%{_datadir}/applications/zen-tab-sync.desktop

for size in 16 24 32 48 64 128 256 512; do
  install -Dm644 assets/icons/zen-tab-sync-${size}.png \
    %{buildroot}%{_datadir}/icons/hicolor/${size}x${size}/apps/zen-tab-sync.png
done

# Also alongside the script itself, so the app's own window/taskbar icon
# (loaded at runtime relative to its install dir) resolves the same way it
# does when run portably from the shared drive.
for size in 16 24 32 48 64 128 256; do
  install -Dm644 assets/icons/zen-tab-sync-${size}.png \
    %{buildroot}%{_datadir}/zen-tab-sync/assets/icons/zen-tab-sync-${size}.png
done

mkdir -p %{buildroot}%{_bindir}
cat > %{buildroot}%{_bindir}/zen-tab-sync <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/share/zen-tab-sync/zen_tab_sync.py "$@"
EOF
chmod 755 %{buildroot}%{_bindir}/zen-tab-sync

%files
%{_bindir}/zen-tab-sync
%{_datadir}/zen-tab-sync/
%{_datadir}/applications/zen-tab-sync.desktop
%{_datadir}/icons/hicolor/*/apps/zen-tab-sync.png
%license qml/M3E/fonts/LICENSE-MaterialIcons.txt

%post
/bin/touch --no-create %{_datadir}/icons/hicolor &>/dev/null || :
/usr/bin/gtk-update-icon-cache %{_datadir}/icons/hicolor &>/dev/null || :
/usr/bin/update-desktop-database %{_datadir}/applications &>/dev/null || :

%postun
/bin/touch --no-create %{_datadir}/icons/hicolor &>/dev/null || :
/usr/bin/gtk-update-icon-cache %{_datadir}/icons/hicolor &>/dev/null || :
/usr/bin/update-desktop-database %{_datadir}/applications &>/dev/null || :

%changelog
* Sun Dec 13 2026 FarPrince <128195764+FarPrince@users.noreply.github.com> - 2.1.1-1
- History restores a backup's tabs alone unless asked for its settings too.
- Keep skipped extensions' synced data off the drive, and keep Firefox Sync
  from overwriting imported extension settings.
- Merge extension overrides (new tab, search) instead of replacing them.
- Linked or versioned chrome/ folders are copied over, never deleted.
- A settings error no longer stops the tabs from exporting.

* Sun Dec 13 2026 FarPrince <128195764+FarPrince@users.noreply.github.com> - 2.1.0-1
- Sync Zen mods, preferences and extension settings

* Sat Nov 14 2026 FarPrince <128195764+FarPrince@users.noreply.github.com> - 2.0.1-1
- The config file is saved atomically, and an unreadable one is kept aside
  instead of being overwritten (which lost the other OS's settings).
- Import and restore write their backup record before touching Zen's
  profile, so Undo is exact even after one that failed partway.
- A failed export leaves no export on the drive rather than a mix of new
  files under the old manifest.
- Lighter polling: session hashes and summaries are cached by file, the
  window only redraws when something changed, faster session decoding.

* Sat Nov 14 2026 FarPrince <128195764+FarPrince@users.noreply.github.com> - 2.0.0-1
- New Material 3 Expressive window in Qt Quick (PySide6), replacing Tkinter:
  Sync page that compares this PC and the drive workspace by workspace,
  History of exports and backups with Restore, Undo after an import,
  System/Light/Dark theme and accent colors.
- Keeps the last 20 exports in history (configurable); older ones are deleted.
- Same sync folder layout, manifest and config file as 1.x.

* Thu Aug 13 2026 FarPrince <128195764+FarPrince@users.noreply.github.com> - 1.0.1-1
- Fix window/taskbar icon not matching the app icon (Tk never set iconphoto
  or a distinct WM_CLASS, so the window manager fell back to a generic icon).

* Thu Aug 13 2026 FarPrince <128195764+FarPrince@users.noreply.github.com> - 1.0.0-1
- Initial release: GUI + CLI sync of Zen tab/workspace state via a shared drive.
