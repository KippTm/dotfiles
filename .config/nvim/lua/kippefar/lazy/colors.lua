return {
  {
    "sainnhe/gruvbox-material",
    lazy = false,
    priority = 1000, -- Ensures the theme loads before other UI elements
    config = function()
      -- Optional: You can configure the theme here before loading it
      vim.g.gruvbox_material_enable_italic = true
      vim.g.gruvbox_material_background = 'medium' -- 'hard', 'medium', or 'soft'
      -- Apply the colorscheme
      vim.cmd.colorscheme("gruvbox-material")
    end,
  }
}
