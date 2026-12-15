# Модели питомцев

У каждого зверька один и тот же корпус в домике, при чистке и во дворе.
В Blender скрипт собирает кролика из плавно соединённых объёмов и обрабатывает
две модели Mint с лицензией CC0 1.0.

- [Golden Retriever Puppy](https://mint.gg/free-3d-models/golden-retriever-puppy) → `golden-retriever-puppy.glb`
- [Realistic Kitten](https://mint.gg/free-3d-models/realistic-kitten) → `realistic-kitten.glb`

Сохраните оба файла в одном каталоге. В нём запустите
`python /путь/к/tools/pets/walkers.py` с установленными `bpy==4.5.4`
и `scikit-image==0.26.0` в Python 3.11. Результат записывается в
`web/src/pets/walkers.glb`. В архиве три сетки с именами Pet0, Pet1 и Pet2,
ось Y направлена вверх, ось Z вперёд. Нулевой уровень соответствует полу.

Головы и уши строятся в игре по профилям из `shapes.js`. Масштаб, точки
крепления и мимика задаются в `model.js`. В `fur.js` шейдер шага
сдвигает лапы и хвост, а чистка использует координаты поверхности в покое.
