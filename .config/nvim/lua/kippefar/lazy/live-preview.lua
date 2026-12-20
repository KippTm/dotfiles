return {
    "brianhuster/live-preview.nvim",
    dependencies = {
        "nvim-telescope/telescope.nvim",
    },
    cmd = { "LivePreview" },
    keys = {
        { "<leader>lp", "<cmd>LivePreview start<cr>", desc = "LivePreview start" },
        { "<leader>lc", "<cmd>LivePreview close<cr>", desc = "LivePreview close" },
        { "<leader>lf", "<cmd>LivePreview pick<cr>", desc = "LivePreview pick file" },
    },
}
