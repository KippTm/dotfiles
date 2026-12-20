return {
    "nvim-treesitter/nvim-treesitter",
    branch = "main",
    lazy = false,
    build = ":TSUpdate",
    config = function()
        local ts = require("nvim-treesitter")
        local languages = {
            "vimdoc",
            "javascript",
            "typescript",
            "c",
            "lua",
            "rust",
            "jsdoc",
            "bash",
            "go",
            "templ",
            "html",
            "markdown",
            "markdown_inline",
        }

        ts.setup({})
        ts.install(languages)

        vim.treesitter.language.register("templ", "templ")

        local available = nil
        local function is_available(lang)
            if not available then
                available = {}
                for _, name in ipairs(ts.get_available()) do
                    available[name] = true
                end
            end
            return available[lang] == true
        end

        local function enable_treesitter(buf)
            local ok = pcall(vim.treesitter.start, buf)
            if ok then
                vim.bo[buf].indentexpr = "v:lua.require'nvim-treesitter'.indentexpr()"
            end
            if vim.bo[buf].filetype == "markdown" then
                vim.bo[buf].syntax = "on"
            end
            return ok
        end

        local install_tasks = {}

        vim.api.nvim_create_autocmd("FileType", {
            group = vim.api.nvim_create_augroup("kippefar-treesitter", { clear = true }),
            callback = function(args)
                local buf = args.buf
                local ft = args.match
                if ft == "" then
                    return
                end

                local lang = vim.treesitter.language.get_lang(ft)
                if not lang then
                    return
                end

                if not vim.list_contains(ts.get_installed(), lang) and is_available(lang) then
                    if not install_tasks[lang] then
                        install_tasks[lang] = ts.install({ lang })
                    end

                    install_tasks[lang]:await(function(err, ok)
                        if err or not ok then
                            return
                        end
                        vim.schedule(function()
                            if vim.api.nvim_buf_is_valid(buf) and vim.bo[buf].filetype == ft then
                                enable_treesitter(buf)
                            end
                        end)
                    end)
                    return
                end

                enable_treesitter(buf)
            end,
        })
    end,
}
