# Demo photograph credits

[English tour](DEMO.en.md) · [中文导览](DEMO.md) · [数据集交付](DATASET_DELIVERY.zh.md)

The offline demo ships photographs and reads them locally. The links below identify the photographers and the [CC0 1.0 dedication](https://creativecommons.org/publicdomain/zero/1.0/) recorded on each Wikimedia Commons file page. No image host or API key is needed to run the demo. The captions, selected boxes, omissions, reviewer actions and enterprise records are demonstration data.

离线演示使用随包提供的实拍照片。下表列出每张照片的作者与来源，原始页面均标明 CC0 1.0。运行时无需联网下载。说明文字、选取的标注框、预设漏标、审核记录及企业数据由演示提供。框只覆盖教学中选取的对象。

## Street crossings · 街景复核

| Sample / 样例 | Photographer / 摄影师 | Original file page / 来源 |
| --- | --- | --- |
| `barcelona` | Levi Meir Clancy | [Barcelona crosswalk](https://commons.wikimedia.org/wiki/File:Pedestrians_crossing_the_street_in_Barcelona_DSF0993.jpg) |
| `bus-stop` | Junoyun | [Faixa de Pedestres](https://commons.wikimedia.org/wiki/File:Faixa_de_Pedestres.jpg) |
| `crosswalk` | Peter Miranda | [Pedestrians using a crosswalk](https://commons.wikimedia.org/wiki/File:Pedestrians_using_crosswalk_%28Unsplash%29.jpg) |
| `kamiyacho` | Syced | [Kamiya-chō intersection](https://commons.wikimedia.org/wiki/File:Kamiya-ch%C5%8D_intersection.jpg) |
| `quebec-autumn` | Wilfredor | [Québec City street](https://commons.wikimedia.org/wiki/File:Pedestrians_in_a_street%2C_Quebec_City.jpg) |
| `quebec-winter` | Wilfredor | [Rue Saint-Jean in winter](https://commons.wikimedia.org/wiki/File:Rue_Saint-Jean_seen_from_above_in_winter%2C_Quebec_City.jpg) |
| `shibuya` | Asanagi | [Shibuya crossing](https://commons.wikimedia.org/wiki/File:Shibuya_Crossing_2020-05-10.jpg) |
| `tokyo-night` | Syced | [Shibuya at night](https://commons.wikimedia.org/wiki/File:Shibuya_Scramble_crossing.jpg) |

Eight scenes appear at different resolutions across the training, validation and test sets. The 21 JPEGs are unmodified Wikimedia previews. The [catalog](../datakeel/assets/streets/catalog.json) records each resolution, source URL, SHA-256 and reference box. The 22nd entry simulates an interrupted upload. Four validation images deliberately omit pedestrian boxes. Barcelona has no annotation file, so the annotation state is unknown. The original 1,000-image synthetic suite is still available through `datakeel eval-evidence`.

8 个场景以不同分辨率分布在训练、验证和测试集中，便于检查同一照片是否跨集合出现。21 个 JPEG 均使用维基共享资源提供的预览图，另有一个文件模拟上传中断。验证集有 4 张照片刻意漏标行人。巴塞罗那场景缺少标注文件，对应状态为未知。1,000 张合成图继续用于独立的离线评测。

## Harbor and warehouse · 港口与仓储

| Sample / 样例 | Photographer / 摄影师 | Original file page / 来源 |
| --- | --- | --- |
| Aster harbor | Enrapture Media | [Aerial view of a marina](https://commons.wikimedia.org/wiki/File:Aerial_view_of_a_marina_%28Unsplash%29.jpg) |
| Loading bay | AlfvanBeem | [Forklift at Dover](https://commons.wikimedia.org/wiki/File:BOSS_SISU_forklift_at_Dover_pic4.JPG) |
| Warehouse | ProjectManhattan | [Warehouse goods](https://commons.wikimedia.org/wiki/File:Warehouse_goods.jpg) |

The [marina photograph](../datakeel/assets/harbor/SOURCE.txt) supplies 23 different views of boats, with one repeated for review. The [three-image delivery sample](DATASET_DELIVERY.md) includes one copy of the same forklift photograph in each split. The warehouse photograph is the independent control. Peter Miranda and Enrapture Media published their photographs before the Unsplash license changed on 5 June 2017. The linked file pages record their CC0 status.

港口案例从同一张航拍照片中选取 23 个船只区域，再重复其中一个供复核。交付样例将同一张叉车照片分别放入训练集和测试集，用仓库照片作对照。Peter Miranda 和 Enrapture Media 的两张照片发布于 2017 年 6 月 5 日 Unsplash 更改许可之前，文件来源页保留了对应的 CC0 许可记录。
