import pyautogui as pag
import time
import numpy as np

print("===== TESTE PYAutoGUI =====")

# resolução real da tela
width, height = pag.size()

print("RESOLUCAO:", width, height)

# pausa para você ver
time.sleep(2)

print("Teste 1 -> mover mouse para 300,300")

try:
    pag.moveTo(300, 300, duration=1)
    print("OK 1")
except Exception as e:
    print("ERRO 1:", e)

time.sleep(1)

print("Teste 2 -> mover mouse para centro da tela")

try:
    pag.moveTo(width // 2, height // 2, duration=1)
    print("OK 2")
except Exception as e:
    print("ERRO 2:", e)

time.sleep(1)

print("Teste 3 -> coordenadas numpy")

# simulando saída do seu modelo
pos_x = np.array([500.0])[0]
pos_y = np.array([400.0])[0]

print(type(pos_x), pos_x)
print(type(pos_y), pos_y)

try:
    pag.moveTo(int(pos_x), int(pos_y), duration=1)
    print("OK 3")
except Exception as e:
    print("ERRO 3:", e)

time.sleep(1)

print("Teste 4 -> movimento contínuo")

try:
    for i in range(5):
        pag.moveTo(100, 100, duration=0.5)
        pag.moveTo(width - 100, height - 100, duration=0.5)

    print("OK 4")
except Exception as e:
    print("ERRO 4:", e)

print("===== FIM DOS TESTES =====")
