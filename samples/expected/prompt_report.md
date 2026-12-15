# 提示词检查

## 分块

- **角色（12）** · rain\_style， (rain\_style:1.05)， old\_mira， (black hair:1.2)， 银发， blue eyes， green eyes， school uniform， armor， brown hair， red eyes， raincoat
- **场景（3）** · night street， neon reflections， light rain
- **镜头（2）** · 35mm， close-up
- **材质（2）** · wet leather， metallic texture
- **负向（4）** · watermark， lowres， 蓝眼， motion blur
- **未分块（0）**

## 检查结果

- **冲突 · TRAIT_CONFLICT** 巡夜人有多组发色，检查是否有意组合。
  - 角色，巡夜人 · 提示词第 3 行 · (black hair:1.2)
  - 角色，巡夜人 · 提示词第 3 行 · 银发
- **冲突 · TRAIT_CONFLICT** 巡夜人有多组瞳色，检查是否有意组合。
  - 角色，巡夜人 · 提示词第 3 行 · blue eyes
  - 角色，巡夜人 · 提示词第 3 行 · green eyes
- **冲突 · TRAIT_CONFLICT** 巡夜人有多组服装，检查是否有意组合。
  - 角色，巡夜人 · 提示词第 3 行 · school uniform
  - 角色，巡夜人 · 提示词第 3 行 · armor
- **冲突 · POS_NEG** 同一标签出现在正向和负向。
  - 角色，巡夜人 · 提示词第 3 行 · blue eyes
  - 负向 · 提示词第 13 行 · 蓝眼
- **警告 · TRIGGER_DUPLICATE** 正向重复触发词 rain\_style。
  - 角色，巡夜人 · 提示词第 3 行 · rain\_style
  - 角色，巡夜人 · 提示词第 3 行 · (rain\_style:1.05)
- **警告 · TRIGGER_MISSING** 正向缺少触发词 coat\_detail。
- **警告 · STALE_TRIGGER** 正向包含待移除的旧词 old\_mira。
  - 角色，巡夜人 · 提示词第 3 行 · old\_mira
- **警告 · TOO_LONG** 正向共有 19 个标签，超过 16。
