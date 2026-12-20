# Herdr + Neovim Cheat Sheet   (q or Esc to close  |  / to search)

## Mental Model
- **Herdr (outer layer)** = Projects (Workspaces), Modes (Tabs), Split Terminals/Agents (Panes)
- **Neovim (inner layer)** = Code editing, Code splits, LSP, Git, Undo history
- **Herdr prefix** = `Ctrl-b`    |    **Neovim leader** = `Space`

---

## Herdr — Workspaces & Switching
| Key                 | Action                                         |
|---------------------|------------------------------------------------|
| `Ctrl-b g`          | Fuzzy **Goto** switcher (workspaces/tabs/agents) |
| `Ctrl-b w`          | Workspace picker                               |
| `Ctrl-b N`          | New workspace (`Shift+n`)                      |
| `Ctrl-b W`          | Rename current workspace (`Shift+w`)           |
| `Ctrl-b D`          | Close current workspace (`Shift+d`)            |
| `Ctrl-b Shift+1..9` | Jump directly to workspace 1..9                |

## Herdr — Tabs (Inside a Workspace)
| Key              | Action                                         |
|------------------|------------------------------------------------|
| `Ctrl-b c`       | New tab (instant, no name prompt)              |
| `Ctrl-b 1..9`    | Jump to tab 1..9                               |
| `Ctrl-b n` / `p` | Next / Previous tab                            |
| `Ctrl-b T`       | Rename tab (`Shift+t`)                         |
| `Ctrl-b X`       | Close tab (`Shift+x`)                          |

## Herdr — Panes & Layout
| Key              | Action                                         |
|------------------|------------------------------------------------|
| `Ctrl-b v`       | Vertical split (left / right)                  |
| `Ctrl-b -`       | Horizontal split (top / bottom)                |
| `Ctrl-b h/j/k/l` | Focus pane left / down / up / right            |
| `Ctrl-b Tab`     | Toggle back-and-forth with **last pane**       |
| `Ctrl-b z`       | **Zoom / unzoom** current pane (fullscreen!)   |
| `Ctrl-b r`       | Enter resize mode (`h/j/k/l`, `Esc` to exit)   |
| `Ctrl-b P`       | Rename pane (`Shift+p`)                        |
| `Ctrl-b x`       | Close pane                                     |
| `Ctrl-b b`       | Toggle sidebar (compact rail vs full)          |

## Herdr — Agents, Worktrees & System
| Key              | Action                                         |
|------------------|------------------------------------------------|
| `Ctrl-b o`       | Jump to latest notification / finished agent   |
| `Ctrl-b [` / `]` | Previous / Next agent                          |
| `Ctrl-b G`       | New **git worktree** workspace (`Shift+g`)     |
| `Ctrl-b Alt+g`   | Open existing git worktree                     |
| `Ctrl-b e`       | Open pane scrollback in **Neovim** (`$EDITOR`) |
| `Ctrl-b u`       | Open **Token Usage** tracker popup             |
| `Ctrl-b C`       | Open this **Cheat Sheet** (`Shift+c`)          |
| `Ctrl-b s`       | Herdr settings UI                              |
| `Ctrl-b ?`       | Herdr built-in keybind help                    |
| `Ctrl-b R`       | Reload `~/.config/herdr/config.toml` live      |
| `Ctrl-b q`       | Detach client (server & agents keep running)   |

---

## Neovim — Navigation & Telescope (`<leader>` = `Space`)
| Key                    | Action                                         |
|------------------------|------------------------------------------------|
| `Ctrl-p`               | Find **git files** (Telescope)                 |
| `<leader>ff`           | Find **all files** (Telescope)                 |
| `<leader>fs`           | **Grep string** across project (Telescope)     |
| `<leader>fe`           | Open netrw file explorer (`:Ex`, tree view)    |
| `Ctrl-h/j/k/l` / `Ctrl-\` | Move between splits (`vim-tmux-navigator`)  |
| `Ctrl-f`               | Open `tmux-sessionizer`                        |

## Neovim — Editing, Clipboard & Previews
| Key                                 | Action                                      |
|-------------------------------------|---------------------------------------------|
| `<leader>y`                         | Yank to system clipboard (Normal mode)      |
| `u` / `Ctrl-r`                      | Undo / Redo                                 |
| `<leader>u`                         | Toggle **Undotree**                         |
| `<leader>pv`                        | Toggle preview (Markdown / HTML / Image)    |
| `<leader>lp` / `lc` / `lf`          | LivePreview start / close / pick file       |

## Neovim — LSP, Diagnostics & Completion
| Key                 | Action                                         |
|---------------------|------------------------------------------------|
| `K`                 | Hover documentation (built-in)                 |
| `grr` / `gri`       | References / Implementations (built-in)        |
| `grn` / `gra`       | Rename symbol / Code action (built-in)         |
| `[d` / `]d`         | Previous / Next diagnostic (built-in)          |
| `Ctrl-n` / `Ctrl-p` | Next / Previous completion item (Insert)       |
| `Ctrl-y`            | Confirm completion (Insert)                    |
| `Ctrl-a`            | Trigger completion manually (Insert)           |

## Neovim — Git (vim-fugitive)
| Key          | Action                                         |
|--------------|------------------------------------------------|
| `<leader>gs` | Open Git status (`:Git`)                       |
| `<leader>p`  | Push (inside Fugitive buffer)                  |
| `<leader>P`  | Pull `--rebase` (inside Fugitive buffer)       |
| `<leader>t`  | `:Git push -u origin ` (inside Fugitive)       |

---

## Core Daily Workflows
1. **Code + Agent side-by-side**: Split vertically (`Ctrl-b v`), run `nvim` left and `agy`/`gemini` right. Zoom Neovim fullscreen with `Ctrl-b z` while writing; hit `Ctrl-b Tab` to jump to the agent.
2. **Parallel agent refactor**: Press `Ctrl-b G` to spin up a fresh git worktree + workspace so an agent works isolated from your current branch.
3. **Search/yank noisy terminal output**: Press `Ctrl-b e` in any Herdr pane to open its full scrollback in Neovim, search with `/`, and copy with `<leader>y`.
4. **Respond to finished agents**: When a toast pops up or a sidebar icon changes, hit `Ctrl-b o` to jump straight to it, then `Ctrl-b Tab` to hop right back.

---
*Config files: `~/.config/herdr/config.toml`, `~/.config/herdr/cheatsheet.md`, `~/.config/nvim/lua/kippefar/`*
