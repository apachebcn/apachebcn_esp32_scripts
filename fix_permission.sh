# 1. Poner todos los directorios en 755 (rwxr-xr-x)
find .. -type d -exec chmod 755 {} +

# 2. Poner TODOS los archivos en 644 (rw-r--r--) por defecto (quita ejecución a todo)
find .. -type f -exec chmod 644 {} +

# 3. Devolver el permiso de ejecución SOLO a los scripts y ejecutables que nos interesan
find .. -type f -name "*.sh" -exec chmod +x {} +
find .. -type f -name "*.py" -exec chmod +x {} +