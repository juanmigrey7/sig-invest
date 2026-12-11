# Resumen ejecutivo para aprobar (9 de diciembre de 2026)

## Qué vamos a construir
Un motor central que sirve para cualquier ciudad, más una carpeta para cada mercado. La primera es Manizales. El motor guarda todo en PostGIS, calcula los puntajes y los muestra en un mapa local hecho con MapLibre y deck.gl. La carpeta de Manizales sabe de dónde salen los datos de esta ciudad y cómo leerlos. Para sumar otra ciudad o Dubái, basta con agregar otra carpeta.

**Lo que más cambió el diseño:** los servidores de la Alcaldía, de Corpocaldas y de La Patria no responden desde fuera de Colombia. Por eso los recolectores van a correr en tu portátil y no en la nube.

## Veredicto por fuente
| Fuente | Veredicto |
|---|---|
| Capas del POT (servidor SIG de la Alcaldía) | **Viable.** Hay que confirmar que te abran los 4 enlaces |
| Predios (capas de la Alcaldía) | **Viable, con cuidado.** Excluimos los datos de propietarios. La versión oficial completa se consigue con un derecho de petición |
| Remates: edictos de La Patria | **Viable y es la mejor fuente.** Falta que decidas en la tarjeta |
| Remates: Rama Judicial | Viable para confirmar cada aviso |
| SAE, CISA, DIAN, El Martillo | Más adelante |
| Fincaraíz | **Viable** (lectura diaria lenta) |
| Properati y Metrocuadrado | Viable por alertas de correo |
| Histórico de Properati (2020–21) | **Viable.** Nos da precios de referencia desde el primer día |
| Ciencuadras, Mercado Libre, Facebook | Solo manual |
| SECOP II y curadurías | **Viables.** Son la mejor señal de obras y licencias |
| Precios reales de venta | **No existen gratis.** Trabajaremos con precios pedidos y los marcaremos así |
| Coordenada Urbana | Se conecta al final, cargando los archivos de Excel que exporta |

## Los 5 riesgos principales
1. El servidor SIG de la Alcaldía se cae o cambia. Para eso guardamos copias locales y pedimos los datos formalmente.
2. Datos personales (propietarios, demandados, vendedores particulares). Para eso nunca los guardamos.
3. Que un portal nos bloquee. Para eso consultamos a ritmo bajo, el sistema se detiene si lo bloquean y usamos las alertas por correo como respaldo.
4. Que tomemos el precio pedido por precio real. Para eso lo etiquetamos en todas partes y más adelante podemos sumar Coordenada Urbana.
5. Que el POT cambie este mes por el ajuste del sismo. Para eso guardamos versiones de la normativa.

## Decisiones que necesito de ti
1. **"Aprobado"** a esta arquitectura para empezar la Fase 0.
2. **Sistema operativo** del portátil, si tienes Python, Git o PostgreSQL instalados, y si tienes cuenta de GitHub. Si me das el visto bueno, creo ahí un repositorio privado.
3. **La Patria**: elige en la tarjeta.
4. ¿Te **redacto los derechos de petición** a Planeación, MASORA y Corpocaldas? Los enviarías tú.
5. Para las alertas por correo: ¿te parece crear un **Gmail gratuito dedicado** a esto?
