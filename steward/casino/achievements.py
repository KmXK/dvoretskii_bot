def achievements_for(total_games: int, total_wins: int, chess_games: int, checkers_games: int) -> list[dict]:
    achievements = []
    if total_games >= 5:
        achievements.append({"id": "first_steps", "title": "Первые шаги", "description": "Сыграть 5 матчей"})
    if total_games >= 25:
        achievements.append({"id": "veteran", "title": "Ветеран", "description": "Сыграть 25 матчей"})
    if total_wins >= 10:
        achievements.append({"id": "winner10", "title": "Победитель", "description": "Одержать 10 побед"})
    if total_wins >= 50:
        achievements.append({"id": "winner50", "title": "Легенда", "description": "Одержать 50 побед"})
    if chess_games >= 10:
        achievements.append({"id": "chess_master", "title": "Шахматист", "description": "Сыграть 10 партий в шахматы"})
    if checkers_games >= 10:
        achievements.append({"id": "checkers_master", "title": "Шашист", "description": "Сыграть 10 партий в шашки"})
    return achievements
