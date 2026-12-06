# Custom Pie Menu

A Blender add-on for building your own pie menus: Blender commands with their settings, Python scripts, nested pie menus and hover lists, each opened with a shortcut you choose. Hold the shortcut, point at a button and release the key to run it, like Blender's built-in pies.

- Eight directions, several rows and buttons per direction, icons (Blender's or your own images)
- **Blender command** buttons with stored arguments, **Python script** buttons, **Pie submenu** buttons that swap the wheel for another pie, and **Submenu list** buttons that open a list beside them on hover
- Right-click any Blender button → **Add to Custom Pie Menu…** to copy it with its arguments
- Per-direction distance, colors and opacity, or Blender theme colors
- Import / export as JSON

Requires **Blender 4.2 or newer** (tested with 4.2 LTS, 4.5 and 5.2 LTS). License: GPL-2.0-or-later.

![A real set of pies: hold the key, point, release](docs/user_pies.gif)

*Two pies from a working setup: **MAIN** on the 1 key (with a **UV** hover list) and **SNAP AND ORIENT** on the ` key, buttons with custom icons and commands of other add-ons.*

## Installation

Pick one of the three ways. Close Blender before using the terminal installers.

### A. From the terminal (recommended: updates show up in Blender)

**Windows** (PowerShell):

```powershell
irm https://raw.githubusercontent.com/Jurassik94/custom-pie-menu/main/install.ps1 | iex
```

**macOS / Linux**:

```sh
curl -fsSL https://raw.githubusercontent.com/Jurassik94/custom-pie-menu/main/install.sh | sh
```

The installer finds the newest Blender 4.2+ (`C:\Program Files\Blender Foundation\…` on Windows, `/Applications/Blender.app` on macOS, `blender` on `PATH`), adds this project's extension repository to Blender and installs and enables the add-on. To choose a Blender build, download the script and pass its path:

```powershell
.\install.ps1 -Blender "D:\Blender\blender-5.2\blender.exe"
```

```sh
sh install.sh --blender ~/blender-5.2/blender
```

Blender's own **Allow Online Access** setting is not changed; the installer allows network access only for the commands it runs.

### B. Manual ZIP

1. Download **CustomPieMenu-x.y.z.zip** from the [latest release](https://github.com/Jurassik94/custom-pie-menu/releases/latest). Do not unpack it.
2. In Blender: **Edit → Preferences → Get Extensions**, open the **⌄** menu at the top right, choose **Install from Disk…** and select the ZIP. (Dragging the ZIP into the Blender window also works.)

The same from a terminal, without network access:

```powershell
.\install.ps1 -Zip "$HOME\Downloads\CustomPieMenu-1.5.0.zip"
```

```sh
sh install.sh --zip ~/Downloads/CustomPieMenu-1.5.0.zip
```

### C. Add the repository in Blender

1. **Edit → Preferences → Get Extensions → Repositories (⌄ menu) → + → Add Remote Repository**.
2. URL: `https://github.com/Jurassik94/custom-pie-menu/releases/latest/download/index.json`
3. Search for **Custom Pie Menu** in Get Extensions and click **Install**.

This needs **Allow Online Access** (Preferences → System → Network).

## Updating

Your menus are kept across updates.

| Installed with | Update by |
| --- | --- |
| A. terminal installer | running the same installer command again, or **Get Extensions → Check for Updates** in Blender (needs Allow Online Access) |
| B. manual ZIP | installing the newer ZIP the same way |
| C. repository | **Get Extensions → Check for Updates**, then **Update** |

Use one way per Blender. If the add-on is installed twice (for example from a ZIP and from the repository), the copy enabled last takes over the menus of the other and disables it.

### Upgrading from 1.3 or older

Versions up to 1.3.2 were legacy add-ons; 1.4 is a Blender extension. Install 1.4 with any of the ways above: it copies your menus, scripts, icons and shortcuts from the old add-on and disables the old one. To be safe, press **Save Configuration** in the old version first. Menus that used the removed **Blender native** appearance switch to the **Blender theme** colors. When everything works, you can remove the old add-on in **Preferences → Add-ons** (its folder in `scripts/addons/custom_pie_menu`); your menus stay.

## Uninstalling

**Preferences → Get Extensions**, find Custom Pie Menu, **⌄ → Uninstall**. Before uninstalling, use **Export** in the editor if you want to keep your menus as a file.

## Using it

### First pie

In the 3D Viewport, hold **Ctrl + Shift + Q**: the example **Modeling** pie opens. Point at a button and release **Q** to run it. Releasing over the center or empty space closes the pie without running anything; **Esc** or right-click cancels. (Vertex / Edge / Face need Edit Mode on a mesh; unavailable commands are dimmed and the reason shows on hover.)

The modifiers (Ctrl, Shift…) may be released early; the pie stays open while the main key is held. Rest the pointer on a **Pie submenu** button for about 0.35 s to enter it, or click it while holding the key.

**Open Pie** in the editor (or **F3 → Custom Pie: Choose Menu**) opens a pie for clicking instead: click a button, **Tab / Shift+Tab** and **Enter** select with the keyboard, **Esc** goes back.

### Adding a command

The quickest way: **right-click any Blender button or menu item → Add to Custom Pie Menu…**, choose the pie and the direction, **OK**. The command is copied with its current arguments.

![Right-click a menu item, add it to a pie and run it from the pie](docs/add_command.gif)

Or in the editor: pick a direction on the **Wheel**, **Add**, then **Find Blender Command**. **Edit…** next to *Arguments* shows the command's arguments as regular fields.

![Add a button in the editor, find a command and set its arguments](docs/add_command_editor.gif)

### The editor

Press **N** in the 3D Viewport and open the **Custom Pie** tab (the same editor is in the add-on's preferences). Each section is a panel: click its header to fold it, Ctrl+click to fold all the others, drag the grip to reorder. In the preferences, the two arrows next to Save Configuration fold or unfold all sections.

**Save Configuration** turns red with a `*` while there are unsaved changes (menus, or script drafts in the Text Editor).

- **Menus** — the list of pies. **+** adds, the copy icon duplicates, **−** removes. The checkbox turns a pie and its shortcut off.
- **Menu settings** — the name shown in the pie's center, and **Select by direction**: like built-in pies, the pointer's direction picks a block that holds a single button, so you do not need to touch it.
- **Shortcut** — **Record**, then press the keys: the button reads *Press keys…* while it waits; Esc or a click cancels. Only keyboard keys can open a pie (a mouse button would take over clicking in the editor). Choose the editor it works in; conflicts with other pies or Blender shortcuts are listed in red.
- **Wheel** — the pie seen from above: each cell is a direction with its first button and how many more it has (`Move +2`). Click a cell to select the direction for new buttons and for **Block appearance**.
- **Block appearance** — **Colors**: *Blender theme* (like built-in pies, with one opacity for the whole wheel) or *Per-block colors* (color, opacity and text color per direction). **Distance from center** moves the selected block. **Group backgrounds** and **Button height** apply to the whole pie.
- **Buttons** — every button, grouped by direction. **+** on a direction adds a button there. The grip icon picks a button up; then click where it should go (after a button, into a submenu list or first in a direction). The checkbox hides a button without deleting it.
- **Button settings** — label, action type, direction, **Same row as previous** (several buttons in one row), icons and the action itself.

### Button types

- **Blender command** — **Find Blender Command** searches all operators, including other add-ons'. **Arguments → Edit…** opens the command's arguments as fields, like in the keymap editor; only fields you change (shown bright) are stored, the grey ones keep Blender's defaults. The same arguments are in the **JSON** field, for example `{"type": "VERT"}`. **Run mode**: *Interactive* (like a menu button: modal tools follow the mouse), *Immediate* (stored arguments, no dialogs) or *Run, then adjust (F9)* (opens the Adjust Last Operation panel). **Validate Button** checks the command without running it.
- **Python script** — see below.
- **Pie submenu** — replaces the wheel with another of your pies.
- **Submenu list (hover)** — shows its own list of buttons beside it when the pointer rests on it; lists can contain lists.
- **Spacer** — empty space in a block.

Right-click a Blender button (a menu item, a tool, Add → Mesh → Cube…) and choose **Add to Custom Pie Menu…** to add it with its current arguments to a pie, direction or list.

### Python script buttons

1. Add a button and set **Action** to **Python script**.
2. **Edit in Text Editor** opens the code (the current area becomes a Text Editor if there is none).
3. Write the code, then press **Save Configuration** (in the editor, or in the Text Editor sidebar → *Text* tab → **Pie Script**). It copies the code into the button; code with a syntax error is not copied and the error is reported. **Apply to Pie Button** copies it without saving.
4. **Shift F5** brings the 3D Viewport back.

The script gets `bpy`, `context` (`C`) and `bpy.data` (`D`), runs in the editor where the pie was opened and is one Ctrl+Z step.

![Write a script for a pie button and run it](docs/script_button.gif)

**Custom icons**: Button settings → Icons → **Load Custom Icon** (PNG, JPEG, BMP, TGA, TIFF; PNG with transparency works best). The image is embedded in the button, so exports carry it.

### Saving, import and export

Press **Save Configuration** after changes. It saves Blender's preferences and writes a copy of all pies to `configuration.json` in the add-on's data folder; if the preferences are ever reset, the pies come back from that file.

**Export** writes all pies to a JSON file; **Import** adds the pies of a file (shortcuts of imported pies are off until you enable them). **Python script buttons from imported files are turned off**: a script can do anything on your computer, so read each one before ticking it.

### Several Blender windows or instances

Each running Blender keeps its own copy of the pies. When one saves its pies, the others show *Another Blender saved menus* with **Load Them** and **Keep Mine**, and **Save Configuration** asks before overwriting pies saved by another instance. If a Blender that never saved its pies writes the preferences on quit (Blender's auto-save), the pies from the last **Save Configuration** are restored at the next start; the replaced state is kept as a backup file in the data folder.

### Where data is stored

The add-on's data folder (configuration copy, backups, icon files) is Blender's per-extension user folder, for example on Windows `%APPDATA%\Blender Foundation\Blender\5.2\extensions\.user\<repository>\custom_pie_menu`. Backups are named `before-*.json` and can be loaded with **Import**.

## Troubleshooting

- **The shortcut does nothing** — check that the pie and its shortcut are enabled, that the pointer is over the editor chosen in **Shortcut**, and the red conflict messages under it.
- **The installer says Blender is running** — close all Blender windows; a running Blender would overwrite the installation when it quits.
- **A command is dimmed** — it is not available in the current mode, editor or selection (Blender's own check); hover it to see why.

## Development

```
custom_pie_menu/        the extension (blender_manifest.toml, __init__.py, styled.py, …)
tests/                  background tests (run_all.ps1), GUI checks, release builder
install.ps1, install.sh terminal installers
```

Run the tests against a Blender build, each in a fresh profile:

```powershell
powershell -File tests\run_all.ps1 -Blender "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
```

Build the ZIP (Python 3.11+): `python tests/build_release.py dist --latest-copy`.

**Releasing**: raise `version` in `custom_pie_menu/blender_manifest.toml` and `bl_info` in `__init__.py`, commit, then push a tag `vX.Y.Z`. The *Release* workflow builds `CustomPieMenu-X.Y.Z.zip`, `CustomPieMenu.zip` and the repository listing `index.json`, and publishes them as a GitHub release; Blender installations that use the repository see the update.

## License

GPL-2.0-or-later. The bundled icon sheets are Blender's icons (GPL-2.0-or-later, Blender Authors); see `custom_pie_menu/assets/NOTICE.txt`.
