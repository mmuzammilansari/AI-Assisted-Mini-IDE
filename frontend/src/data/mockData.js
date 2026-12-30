export const codeSamples = {
  'main.c': `#include <stdio.h>

int main() {
    int a, b, sum, i;

    printf("Enter first number: ");
    scanf("%d", &a);

    printf("Enter second number: ");
    scanf("%d", &b);

    sum = a + b;
    printf("Sum = %d\\n", sum);

    if (sum > 50) {
        printf("Sum is greater than 50\\n");
    } else {
        printf("Sum is less or equal to 50\\n");
    }

    for (i = 1; i <= 5; i++) {
        printf("Count: %d\\n", i);
    }

    return 0;
}`,
  'utils.c': `#include <stdio.h>
#include "utils.h"

int add_numbers(int a, int b) {
    return a + b;
}
`,
  'utils.h': `#ifndef UTILS_H
#define UTILS_H

int add_numbers(int a, int b);

#endif`,
  'logo.png': '// Binary image asset preview is not editable as source code.',
}
