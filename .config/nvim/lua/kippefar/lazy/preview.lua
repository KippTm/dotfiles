return {
    {
        "folke/snacks.nvim",
        priority = 1000,
        lazy = false,
        opts = {
            image = {
                enabled = true,
                doc = {
                    enabled = true,
                    inline = true,
                    float = true,
                },
            },
        },
        keys = {
            {
                "<leader>pv",
                function()
                    local ft = vim.bo.filetype
                    if ft == "markdown" then
                        require("render-markdown").buf_toggle()
                    elseif ft == "html" then
                        local lp = package.loaded["livepreview"]
                        if lp and lp.is_running() then
                            vim.cmd("LivePreview close")
                        else
                            vim.cmd("LivePreview start")
                        end
                    else
                        Snacks.image.hover()
                    end
                end,
                desc = "Toggle preview (Markdown / HTML / Image)",
            },
        },
    },
    {
        "MeanderingProgrammer/render-markdown.nvim",
        ft = { "markdown" },
        dependencies = { "nvim-treesitter/nvim-treesitter" },
        opts = {
            enabled = false,
        },
    },
}
