# ArcAssets

ArcAssets 用于向 [ArcSaveEditor](https://github.com/wsd233/ArcSaveEditor) 提供 Arcaea 的曲目数据和曲绘。

## API

基础地址为 `https://arc.wsd233.top`，所有接口均使用 `GET`。点击下表中的路径可查看示例。

| 接口 | 请求路径 | 返回格式 |
| --- | --- | --- |
| 版本信息 | [`/v1/version.json`](https://arc.wsd233.top/v1/version.json) | JSON |
| songlist | [`/v1/songlist.json`](https://arc.wsd233.top/v1/songlist.json) | JSON |
| 单曲信息 | [`/v1/songs/{id}/song.json`](https://arc.wsd233.top/v1/songs/axiumcrisis/song.json) | JSON |
| 曲绘 | [`/v1/songs/{id}/{variant}_{size}.jpg`](https://arc.wsd233.top/v1/songs/axiumcrisis/base_256.jpg) | JPG |

### 请求字段

将路径中带花括号的字段替换为实际值。曲目或曲绘不存在时返回 HTTP 404。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | string | 曲目表中的曲目 ID，例如 `axiumcrisis` |
| `variant` | string | 曲绘版本，从该曲目的 `jackets` 中选取。默认曲绘用 `base`，专属曲绘用对应难度编号 |
| `size` | integer | 图片边长，单位为像素，可选 `256` 或 `512` |

### 版本信息

| 字段名 | 数据类型 | 说明 |
| --- | --- | --- |
| `version` | string | 游戏版本号 |
| `songs` | integer | 曲目总数，包含已下架条目 |
| `images` | integer | JPG 文件总数，不同尺寸分别计数 |

### songlist

| 字段名 | 数据类型 | 说明 |
| --- | --- | --- |
| `songs` | array[song] | 曲目数组，包含下方的单曲信息及其他曲目属性 |
| `songs[].jackets` | array[string] | 可用的曲绘版本，例如 `["3", "base"]` |
| `songs[].deleted` | boolean | 可选，为 `true` 时表示曲目已下架 |

### 单曲信息

| 字段名 | 数据类型 | 说明 |
| --- | --- | --- |
| `id` | string | 曲目 ID |
| `deleted` | boolean | 仅已下架曲目返回 `true`，如 [Particle Arts](https://arc.wsd233.top/v1/songs/particlearts/song.json) |
| `title_localized` | object | 多语言曲名 |
| `artist` | string | 曲师 |
| `difficulties` | array[difficulty] | 难度列表，按 `ratingClass` 查找对应难度 |

### 单曲信息中的 difficulties[difficulty]

| 字段名 | 数据类型 | 说明 |
| --- | --- | --- |
| `ratingClass` | integer | 难度编号，`0` PST、`1` PRS、`2` FTR、`3` BYD/INS、`4` ETR |
| `ratingClassAlias` | integer | 可选， `ratingClass` 为 `3` 时，该值为 `1` 表示难度为 INS ，未提供时为 BYD |
| `rating` | integer | 谱面等级 |
| `ratingPlus` | boolean | 仅在谱面等级带 `+` 时返回 `true` |
| `title_localized` | object | 可选，该难度的专属曲名，未提供时沿用单曲信息中的 `title_localized` |
| `artist` | string | 可选，该难度的专属曲师，未提供时沿用单曲信息中的 `artist` |
| `jacketOverride` | boolean | 仅在该难度有专属曲绘时返回 `true`，此时曲绘的 `variant` 填该难度的 `ratingClass`，未返回时填 `base` |

例如，Axium Crisis 的 BYD 难度曲名为 Axium Divergence，`ratingClass` 为 `3`，对应的 512 像素曲绘为 [`/v1/songs/axiumcrisis/3_512.jpg`](https://arc.wsd233.top/v1/songs/axiumcrisis/3_512.jpg)。

## 免责声明

ArcAssets 是非官方资源接口，仅供个人非商业使用。Arcaea 及相关素材的版权归 lowiro 及其他权利人所有。未经权利人许可，请勿转载或再分发。
