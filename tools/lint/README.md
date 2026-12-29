Development tools only; nothing here ships with the app.

    npm --prefix tools/lint ci --ignore-scripts   # once
    npm --prefix tools/lint run format            # lay the code out (JavaScript and Python)
    npm --prefix tools/lint run check             # is it laid out?
    npm --prefix tools/lint run lint              # likely mistakes
