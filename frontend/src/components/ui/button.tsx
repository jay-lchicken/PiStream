import type { ButtonHTMLAttributes } from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { clsx } from "clsx"

const buttonVariants = cva("button inline-flex items-center justify-center gap-2", {
  variants: { variant: { default: "button-primary", outline: "button-outline", ghost: "button-ghost", danger: "button-danger" } },
  defaultVariants: { variant: "default" },
})

export function Button({ className, variant, type = "button", ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof buttonVariants>) {
  return <button type={type} className={clsx(buttonVariants({ variant }), className)} data-slot="button" {...props} />
}
